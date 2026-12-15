"""Station summary (administrators): the flight log of the dates chosen, laid out like the handling agent's invoice,
reconciled with the agent's invoice uploaded for those dates."""
import uuid
from datetime import date

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..deps import Db, audit, ensure_scope, require
from ..models import Contract, Station, SummaryNote, SummaryUpload, User
from ..services import station_summary as ss
from ..storage import get_storage, new_key, read_upload

router = APIRouter(prefix="/stations/{station_id}/summary", tags=["summary"])
KIND = Query("GROUND_HANDLING", pattern="^(AIRPORT|GROUND_HANDLING)$")


def _station(db: Db, user: User, station_id: uuid.UUID) -> Station:
    ensure_scope(user, station_id)
    station = db.get(Station, station_id)
    if station is None:
        raise HTTPException(404, "Not found")
    return station


def _dates(date_from: date, date_to: date) -> None:
    if date_to < date_from:
        raise HTTPException(422, "The end date is before the start date.")
    if (date_to - date_from).days > 92:
        raise HTTPException(422, "Choose at most three months.")


def _kinds(db: Db, station: Station) -> list[str]:
    found = set(db.execute(select(Contract.invoice_kind).where(Contract.station_id == station.id)).scalars()) - {None, ""}
    return sorted(found, key=lambda k: {"AIRPORT": 0, "GROUND_HANDLING": 1}.get(k, 2)) or ["GROUND_HANDLING"]


def _result(db: Db, station: Station, kind: str, date_from: date, date_to: date) -> dict:
    data = ss.build(db, station, kind, date_from, date_to)
    data["kinds"] = [{"kind": k, "label": ss.KIND_LABEL.get(k, k), "agent": (ss.FORMATS.get((station.code, k)) or {}).get("agent")}
                     for k in _kinds(db, station)]
    return data


@router.get("")
def get_summary(station_id: uuid.UUID, db: Db, date_from: date, date_to: date, kind: str = KIND, user: User = require("admin")):
    station = _station(db, user, station_id)
    _dates(date_from, date_to)
    return _result(db, station, kind, date_from, date_to)


@router.post("/upload")
async def upload(station_id: uuid.UUID, db: Db, date_from: date, date_to: date, kind: str = KIND,
                 file: UploadFile = File(...), user: User = require("admin")):
    """The agent's invoice: read with the station's layout. An invoice uploaded again (same number) replaces the
    earlier one."""
    station = _station(db, user, station_id)
    _dates(date_from, date_to)
    fmt = ss.FORMATS.get((station.code, kind))
    if fmt is None:
        raise HTTPException(422, f"The layout of {station.code}'s {ss.KIND_LABEL.get(kind, kind).lower()} is not set up yet. "
                                 "Send a sample invoice so it can be added.")
    data = await read_upload(file, "pdf")
    if fmt.get("forms"):
        return await _upload_forms(db, user, station, kind, date_from, date_to, data, file.filename or "")
    try:
        read = await run_in_threadpool(fmt["reader"], data)
    except ss.ReadError as e:
        raise HTTPException(422, str(e)) from None
    replaced = None
    if read["invoice_no"]:
        replaced = db.execute(select(SummaryUpload).where(SummaryUpload.station_id == station.id, SummaryUpload.kind == kind,
                                                          SummaryUpload.invoice_no == read["invoice_no"])).scalar_one_or_none()
        if replaced is not None:
            db.delete(replaced)
            db.flush()
    warnings = read.pop("warnings")
    up = SummaryUpload(station_id=station.id, kind=kind, invoice_no=read["invoice_no"][:60],
                       period_from=date.fromisoformat(read["period_from"]), period_to=date.fromisoformat(read["period_to"]),
                       data=read, warnings=warnings[:50], file_name=(file.filename or "")[:200], uploaded_by=user.id)
    db.add(up)
    db.flush()
    audit(db, user, "summary.uploaded", "station", station.id, station_id=station.id, kind=kind, invoice_no=up.invoice_no,
          file=file.filename, period=f"{up.period_from} to {up.period_to}", flights=len(read["flights"]),
          replaced=replaced is not None, warnings=len(warnings))
    result = _result(db, station, kind, date_from, date_to)
    result["uploaded"] = {"invoice_no": up.invoice_no, "period_from": up.period_from.isoformat(), "period_to": up.period_to.isoformat(),
                          "flights": len(read["flights"]), "replaced": replaced is not None}
    return result


async def _upload_forms(db: Db, user: User, station: Station, kind: str, date_from: date, date_to: date, data: bytes,
                        filename: str) -> dict:
    """Scanned handwritten forms (Dhaka, Biman): a picture per page, each filled in from its flight to be checked."""
    try:
        pages = (await run_in_threadpool(ss.read_form_pages, data))["pages"]
    except ss.ReadError as e:
        raise HTTPException(422, str(e)) from None
    forms, notes = ss.prefill_forms(db, station, kind, date_from, date_to, len(pages))
    storage = get_storage()
    for f, img in zip(forms, pages):
        f["image"] = new_key("summary-forms", ".jpg")
        storage.put(f["image"], img, "image/jpeg")
    days = [f["std"][:10] for f in forms if f.get("std")]
    up = SummaryUpload(station_id=station.id, kind=kind, invoice_no="",
                       period_from=date.fromisoformat(min(days)) if days else date_from,
                       period_to=date.fromisoformat(max(days)) if days else date_to,
                       data={"forms": True, "flights": forms, "summary": []}, warnings=notes, file_name=filename[:200], uploaded_by=user.id)
    db.add(up)
    db.flush()
    audit(db, user, "summary.uploaded", "station", station.id, station_id=station.id, kind=kind, file=filename, forms=len(forms),
          period=f"{up.period_from} to {up.period_to}")
    result = _result(db, station, kind, date_from, date_to)
    result["uploaded"] = {"invoice_no": "", "period_from": up.period_from.isoformat(), "period_to": up.period_to.isoformat(),
                          "flights": len(forms), "replaced": False, "forms": True, "id": str(up.id)}
    return result


def _upload(db: Db, station: Station, upload_id: uuid.UUID) -> SummaryUpload:
    up = db.get(SummaryUpload, upload_id)
    if up is None or up.station_id != station.id:
        raise HTTPException(404, "Not found")
    return up


@router.get("/upload/{upload_id}")
def get_upload(station_id: uuid.UUID, upload_id: uuid.UUID, db: Db, user: User = require("admin")):
    """An upload as read: for scanned forms, every form with its lines and checks."""
    station = _station(db, user, station_id)
    up = _upload(db, station, upload_id)
    fmt = ss.FORMATS.get((station.code, up.kind)) or {}
    forms = [{**{k: v for k, v in f.items() if k != "image"}, "has_image": bool(f.get("image")),
              "checks": ss.form_checks(f) if f.get("items") else []} for f in up.data.get("flights", [])]
    return {"id": str(up.id), "file_name": up.file_name, "kind": up.kind, "forms": forms,
            "lines": [name for name, _, _ in fmt.get("lines", [])]}


@router.get("/upload/{upload_id}/page/{page}.jpg")
def page_image(station_id: uuid.UUID, upload_id: uuid.UUID, page: int, db: Db, user: User = require("admin")):
    station = _station(db, user, station_id)
    up = _upload(db, station, upload_id)
    f = next((x for x in up.data.get("flights", []) if x.get("page") == page), None)
    if f is None or not f.get("image"):
        raise HTTPException(404, "Not found")
    return Response(get_storage().get(f["image"]), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


class FormItem(BaseModel):
    description: str = Field(min_length=1, max_length=120)
    qty: str = Field(pattern=r"^\d+(\.\d+)?$")
    rate: str = Field(pattern=r"^\d+(\.\d+)?$")
    amount: str = Field(pattern=r"^\d+(\.\d+)?$")


class FormIn(BaseModel):
    date: date
    flight: str = Field(min_length=2, max_length=12)
    serial: str = Field("", max_length=30)
    reg: str = Field("", max_length=12)
    form_total: str | None = Field(None, pattern=r"^\d+(\.\d+)?$")
    remark: str = Field("", max_length=500)
    items: list[FormItem] = Field(max_length=40)


@router.put("/upload/{upload_id}/form/{page}")
def save_form(station_id: uuid.UUID, upload_id: uuid.UUID, page: int, body: FormIn, db: Db, date_from: date, date_to: date,
              kind: str = KIND, user: User = require("admin")):
    """A form checked against its page: what it says is saved and counted in the summary."""
    station = _station(db, user, station_id)
    up = _upload(db, station, upload_id)
    flights = [dict(f) for f in up.data.get("flights", [])]
    i = next((n for n, f in enumerate(flights) if f.get("page") == page), None)
    if i is None:
        raise HTTPException(404, "Not found")
    before = flights[i]
    dep = (before.get("std") or "")[11:16] or "00:00"
    flights[i] = {**before, "status": "ENTERED", "serial": body.serial.strip(), "flight_out": ss._flight(body.flight),
                  "reg": body.reg.strip().upper(), "std": f"{body.date.isoformat()}T{dep}",
                  "form_total": f"{float(body.form_total):.2f}" if body.form_total else None, "remark": body.remark.strip(),
                  "items": [{"description": it.description, "qty": it.qty, "rate": f"{float(it.rate):.2f}",
                             "amount": f"{float(it.amount):.2f}"} for it in body.items if float(it.qty) or float(it.amount)]}
    days = [f["std"][:10] for f in flights if f.get("std")]
    up.data = {**up.data, "flights": flights}
    if days:
        up.period_from, up.period_to = date.fromisoformat(min(days)), date.fromisoformat(max(days))
    db.flush()
    audit(db, user, "summary.form_checked", "station", station.id, station_id=station.id, kind=up.kind, file=up.file_name, page=page,
          serial=body.serial, date=body.date.isoformat(), flight=body.flight, total=body.form_total,
          lines="; ".join(f"{it.description} {it.qty} x {it.rate} = {it.amount}" for it in body.items)[:600],
          was=before.get("status"))
    return _result(db, station, kind, date_from, date_to)


@router.delete("/upload/{upload_id}")
def remove_upload(station_id: uuid.UUID, upload_id: uuid.UUID, db: Db, date_from: date, date_to: date, kind: str = KIND,
                  user: User = require("admin")):
    station = _station(db, user, station_id)
    up = _upload(db, station, upload_id)
    for f in up.data.get("flights", []):
        if f.get("image"):
            try:
                get_storage().delete(f["image"])
            except Exception:
                pass
    audit(db, user, "summary.removed", "station", station.id, station_id=station.id, kind=up.kind, invoice_no=up.invoice_no,
          file=up.file_name)
    db.delete(up)
    db.flush()
    return _result(db, station, kind, date_from, date_to)


class NoteIn(BaseModel):
    kind: str = Field(pattern="^(AIRPORT|GROUND_HANDLING)$")
    line_key: str = Field(min_length=1, max_length=200)
    date_from: date
    date_to: date
    text: str = Field("", max_length=2000)


@router.put("/note")
def set_note(station_id: uuid.UUID, body: NoteIn, db: Db, user: User = require("admin")):
    """The explanation of a difference, for the dates shown. Saved empty, the system's own reason shows again."""
    station = _station(db, user, station_id)
    note = db.execute(select(SummaryNote).where(SummaryNote.station_id == station.id, SummaryNote.kind == body.kind,
                                                SummaryNote.line_key == body.line_key, SummaryNote.date_from == body.date_from,
                                                SummaryNote.date_to == body.date_to)).scalar_one_or_none()
    before = note.text if note else None
    text = body.text.strip()
    if not text and note is not None:
        db.delete(note)
    elif text and note is None:
        db.add(SummaryNote(station_id=station.id, kind=body.kind, line_key=body.line_key, date_from=body.date_from,
                           date_to=body.date_to, text=text, updated_by=user.id))
    elif text:
        note.text, note.updated_by = text, user.id
    db.flush()
    audit(db, user, "summary.explained", "station", station.id, station_id=station.id, kind=body.kind, line=body.line_key,
          period=f"{body.date_from} to {body.date_to}", before=before, after=text or None)
    return _result(db, station, body.kind, body.date_from, body.date_to)


@router.get("/summary.xlsx")
def export(station_id: uuid.UUID, db: Db, date_from: date, date_to: date, kind: str = KIND, user: User = require("admin")):
    station = _station(db, user, station_id)
    _dates(date_from, date_to)
    data = ss.build(db, station, kind, date_from, date_to)
    return Response(ss.xlsx(data), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{station.code}_{kind.lower()}_summary_{date_from}_{date_to}.xlsx"'})
