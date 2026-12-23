"""Station summary (administrators): the flight log of the dates chosen, laid out like the handling agent's invoice,
reconciled with the agent's invoice uploaded for those dates."""
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..deps import Db, audit, ensure_scope, require
from ..models import Contract, DiscrepancyRecord, InvoiceDispute, Station, SummaryNote, SummaryUpload, User
from ..services.controls import currency_of
from ..services.discrepancy_sync import describe, party_for, sync_record
from ..services import pdf_tables, standard_invoice
from ..services import station_summary as ss
from ..storage import get_storage, new_key, read_upload
from .disputes import as_dict as dispute_dict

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


def _has_disputes(db: Db, up: SummaryUpload) -> bool:
    return db.execute(select(InvoiceDispute.id).where(InvoiceDispute.upload_id == up.id,
                                                      InvoiceDispute.status != "WITHDRAWN").limit(1)).first() is not None


def _kinds(db: Db, station: Station) -> list[str]:
    found = set(db.execute(select(Contract.invoice_kind).where(Contract.station_id == station.id)).scalars()) - {None, ""}
    return sorted(found, key=lambda k: {"AIRPORT": 0, "GROUND_HANDLING": 1}.get(k, 2)) or ["GROUND_HANDLING"]


def _result(db: Db, station: Station, kind: str, date_from: date, date_to: date) -> dict:
    data = ss.build(db, station, kind, date_from, date_to)
    if data.get("listing"):
        # An invoice listing (KLIA): each row reconciled with the flight log in its own dates.
        rows = data["listing"]
        up = sum((Decimal(r["amount"]) for r in rows), Decimal(0))
        sysa = sum((Decimal(r["system_amount"] or 0) for r in rows), Decimal(0))
        data["totals"] = {"system": f"{sysa:.2f}", "uploaded": f"{up:.2f}", "difference": f"{up - sysa:.2f}"}
        data["differences"] = sum(1 for r in rows if r["flag"])
    ids = [uuid.UUID(u["id"]) for u in data.get("uploads", [])]
    names = {u.id: u.full_name for u in db.execute(select(User)).scalars()}
    data["disputes"] = [dispute_dict(d, names, station) for d in db.execute(
        select(InvoiceDispute).where(InvoiceDispute.upload_id.in_(ids)).order_by(InvoiceDispute.created_at)).scalars()] if ids else []
    data["raise_to"] = party_for(station.code, kind)
    data["currency"] = currency_of(db, station.id, kind)
    data["kinds"] = [{"kind": k, "label": ss.KIND_LABEL.get(k, k), "agent": (ss.FORMATS.get((station.code, k)) or {}).get("agent")}
                     for k in _kinds(db, station)]
    return data


@router.get("/kinds")
def kinds(station_id: uuid.UUID, db: Db, user: User = require("admin")):
    """The invoices this station's reconciliation offers (for the switch on the CAAB reconciliation page)."""
    station = _station(db, user, station_id)
    return [{"kind": k, "label": ss.KIND_LABEL.get(k, k), "agent": (ss.FORMATS.get((station.code, k)) or {}).get("agent")}
            for k in _kinds(db, station)]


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
        # No layout of its own: the standard layout (a table with a row per service line).
        head = await file.read(5)
        await file.seek(0)
        if head.startswith(b"%PDF-") or (file.filename or "").lower().endswith(".pdf"):
            try:
                book = await run_in_threadpool(pdf_tables.workbook_from_pdf, await read_upload(file, "pdf"))
            except pdf_tables.PdfError as e:
                raise HTTPException(422, f"{e} A scanned PDF can't be read this way: enter its lines in the template.") from None
        else:
            book = await read_upload(file, "xlsx")
        try:
            read = await run_in_threadpool(standard_invoice.read, book, standard_invoice.services(db, station, kind, date_from),
                                           date_from, date_to)
        except standard_invoice.ReadError as e:
            raise HTTPException(422, str(e)) from None
    else:
        data = await read_upload(file, fmt.get("upload_as", "pdf"))
        read = None
        if fmt.get("bill_reader"):
            # Dhaka: Biman's typed monthly bill is read as it is; anything else is taken as the scanned handwritten forms.
            try:
                read = await run_in_threadpool(fmt["bill_reader"], data)
            except ss.ReadError:
                read = None
        if read is None and fmt.get("forms"):
            return await _upload_forms(db, user, station, kind, date_from, date_to, data, file.filename or "")
        if read is None:
            try:
                read = await run_in_threadpool(fmt["reader"], data)
            except ss.ReadError as e:
                raise HTTPException(422, str(e)) from None
    replaced = None
    if read["invoice_no"]:
        replaced = db.execute(select(SummaryUpload).where(SummaryUpload.station_id == station.id, SummaryUpload.kind == kind,
                                                          SummaryUpload.invoice_no == read["invoice_no"])).scalar_one_or_none()
        if replaced is not None and _has_disputes(db, replaced):
            raise HTTPException(409, f"Invoice {replaced.invoice_no} has disputes: withdraw them before you upload it again.")
        if replaced is not None and replaced.verified_at is not None:
            raise HTTPException(409, f"Invoice {replaced.invoice_no} is already verified: undo Verified on it before you upload it again.")
        if replaced is not None:
            audit(db, user, "summary.removed", "station", station.id, station_id=station.id, kind=kind, invoice_no=replaced.invoice_no,
                  file=replaced.file_name, upload_id=str(replaced.id), replaced_by_upload=True)
            db.delete(replaced)
            db.flush()
    warnings = read.pop("warnings")
    up = SummaryUpload(station_id=station.id, kind=kind, invoice_no=read["invoice_no"][:60],
                       period_from=date.fromisoformat(read["period_from"]), period_to=date.fromisoformat(read["period_to"]),
                       data=read, warnings=warnings[:50], file_name=(file.filename or "")[:200], uploaded_by=user.id)
    db.add(up)
    db.flush()
    audit(db, user, "summary.uploaded", "station", station.id, station_id=station.id, kind=kind, invoice_no=up.invoice_no,
          upload_id=str(up.id), file=file.filename, period=f"{up.period_from} to {up.period_to}", flights=len(read["flights"]),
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
    if up.verified_at is not None:
        raise HTTPException(409, "This invoice is verified: undo Verified before you remove it.")
    if _has_disputes(db, up):
        raise HTTPException(409, "This invoice has disputes: withdraw them before you remove it.")
    for f in up.data.get("flights", []):
        if f.get("image"):
            try:
                get_storage().delete(f["image"])
            except Exception:
                pass
    audit(db, user, "summary.removed", "station", station.id, station_id=station.id, kind=up.kind, invoice_no=up.invoice_no,
          file=up.file_name, upload_id=str(up.id))
    db.delete(up)
    db.flush()
    return _result(db, station, kind, date_from, date_to)


class RaiseLine(BaseModel):
    line: str = Field(min_length=1, max_length=200)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    reason: str = Field("", max_length=1000)


class RaiseIn(BaseModel):
    raised_to: str = Field(min_length=1, max_length=80)
    lines: list[RaiseLine] = Field(min_length=1, max_length=60)
    mail_text: str = Field("", max_length=20000)
    mailed: bool = False


@router.post("/upload/{upload_id}/raise")
def raise_discrepancy(station_id: uuid.UUID, upload_id: uuid.UUID, body: RaiseIn, db: Db, date_from: date, date_to: date,
                      kind: str = KIND, user: User = require("admin")):
    """Raise a discrepancy with the agent on an uploaded invoice: a dispute on each line chosen, and one row of the
    discrepancy record for them (it then follows the disputes: credit notes, amount recovered, outcome)."""
    station = _station(db, user, station_id)
    up = _upload(db, station, upload_id)
    currency = currency_of(db, station.id, up.kind)
    today = date.today()
    lines = [(x.line.strip(), x.amount) for x in body.lines]
    rec = DiscrepancyRecord(date_raised=today, raised_to=body.raised_to.strip(), station_code=station.code[:3],
                            discrepancy=describe(up, station, lines, currency),
                            action_taken=(f"Mailed to {body.raised_to.strip()} on {today:%d %b %Y}" if body.mailed
                                          else "Raised with the agent")[:300],
                            status="PENDING", outcome="OPEN", currency=currency, upload_id=up.id, mail_text=body.mail_text.strip(),
                            created_by=user.id, updated_by=user.id)
    db.add(rec)
    db.flush()
    for x in body.lines:
        db.add(InvoiceDispute(upload_id=up.id, station_id=station.id, kind=up.kind, invoice_no=(up.invoice_no or up.file_name)[:60],
                              line=x.line.strip(), currency=currency, amount=x.amount, reason=x.reason.strip(), status="RAISED",
                              raised_on=today, record_id=rec.id, created_by=user.id))
    db.flush()
    sync_record(db, rec)
    if not (up.remarks or "").strip():
        up.remarks, up.remarks_by, up.remarks_at = (f"Discrepancy raised with {body.raised_to.strip()} on {today:%d %b %Y}",
                                                    user.id, datetime.now(timezone.utc))
    db.flush()
    audit(db, user, "summary.discrepancy_raised", "station", station.id, station_id=station.id, kind=up.kind,
          invoice_no=up.invoice_no, upload_id=str(up.id), record_id=str(rec.id), raised_to=rec.raised_to,
          lines=len(body.lines), amount=str(rec.expected_amount), mailed=body.mailed)
    return _result(db, station, kind, date_from, date_to)


class ReviewIn(BaseModel):
    remarks: str = Field("", max_length=2000)
    verified: bool = False


@router.put("/upload/{upload_id}/review")
def review_upload(station_id: uuid.UUID, upload_id: uuid.UUID, body: ReviewIn, db: Db, date_from: date, date_to: date,
                  kind: str = KIND, user: User = require("admin")):
    """The verification staff's remarks on an uploaded invoice (optional), and Verified (the invoice is checked)."""
    station = _station(db, user, station_id)
    up = _upload(db, station, upload_id)
    remarks = body.remarks.strip()
    differences = None
    if body.verified and up.verified_at is None:
        data = ss.build(db, station, up.kind, up.period_from, up.period_to)
        differences = data["differences"]
    now = datetime.now(timezone.utc)
    before = {"remarks": up.remarks, "verified": up.verified_at is not None}
    if remarks != (up.remarks or ""):
        up.remarks, up.remarks_by, up.remarks_at = remarks, user.id, now
    if body.verified and up.verified_at is None:
        up.verified_by, up.verified_at = user.id, now
    elif not body.verified and up.verified_at is not None:
        up.verified_by = up.verified_at = None
    db.flush()
    audit(db, user, "summary.reviewed", "station", station.id, station_id=station.id, kind=up.kind, invoice_no=up.invoice_no,
          upload_id=str(up.id), before=before, after={"remarks": remarks, "verified": body.verified}, differences=differences)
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


@router.get("/template.xlsx")
def invoice_template(station_id: uuid.UUID, db: Db, date_from: date, date_to: date, kind: str = KIND, user: User = require("admin")):
    """The standard layout to enter an invoice in, with the station's agreement services to pick from."""
    station = _station(db, user, station_id)
    _dates(date_from, date_to)
    data = standard_invoice.template(station, ss.KIND_LABEL.get(kind, kind), standard_invoice.services(db, station, kind, date_from),
                                     date_from, date_to)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{station.code}_{kind.lower()}_invoice_template.xlsx"'})
