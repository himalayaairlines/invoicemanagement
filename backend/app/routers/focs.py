"""FOCS: the flight dispatch day-to-day record and shift handover, one per day, in the station's own Excel format."""
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select

from ..deps import Db, audit, require
from ..models import FocsDay, SlotMonth, User
from ..services import focs, slot_report
from ..storage import read_upload

router = APIRouter(prefix="/focs", tags=["focs"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

Short = Annotated[str, StringConstraints(max_length=120)]
Text = Annotated[str, StringConstraints(max_length=2000)]
Time = Annotated[str, StringConstraints(pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")]
Day = Annotated[str, StringConstraints(pattern=r"^$|^\d{4}-\d{2}-\d{2}$")]


class Header(BaseModel):
    night_handover_by: Short = ""
    day_takeover_by: Short = ""
    day_handover_by: Short = ""
    night_takeover_by: Short = ""
    rev: Short = ""
    wef: Short = ""


class Aircraft(BaseModel):
    reg: Short = ""
    mel: Short = ""
    mel_note: Short = ""
    cdl: Short = ""
    cdl_note: Short = ""
    note: Short = ""


class Check(BaseModel):
    label: Short = ""
    value: Short = ""


class Metar(BaseModel):
    station: Short = ""
    check: Short = ""


class Contact(BaseModel):
    sn: Short = ""
    title: Short = ""
    name: Short = ""
    contact1: Short = ""
    contact2: Short = ""
    tick: bool = False


class Flight(BaseModel):
    date: Day = ""
    flight_no: Short = ""
    from_: Short = Field("", alias="from")
    to: Short = ""
    std: Time = ""
    sta: Time = ""
    resched: Time = ""
    reg: Short = ""
    door_close: Time = ""
    out: Time = ""
    off: Time = ""
    on: Time = ""
    in_: Time = Field("", alias="in")
    pax: int | None = Field(None, ge=0, le=1000)
    cargo: float | None = Field(None, ge=0, le=100000)
    eet: Time = ""
    rnp: bool = False
    vor: bool = False
    delay_details: Short = ""
    delay_codes: Short = ""
    remarks: Text = ""

    model_config = {"populate_by_name": True}


class Record(BaseModel):
    header: Header
    aircraft: list[Aircraft] = Field(min_length=4, max_length=4)
    checks: list[Check] = Field(min_length=6, max_length=6)
    metar: list[Metar] = Field(min_length=15, max_length=15)
    contacts: list[Contact] = Field(min_length=14, max_length=14)
    contact_note: Text = ""
    flights: list[Flight] = Field(min_length=focs.FLIGHT_ROWS, max_length=focs.FLIGHT_ROWS)
    notes: list[Text] = Field(min_length=3, max_length=3)
    cmp_template: Text = ""
    abnormal_flights: int = Field(0, ge=0, le=100)

    def plain(self) -> dict:
        return self.model_dump(by_alias=True)


class SaveIn(BaseModel):
    record: Record
    # The updated_at the page started from: a save over someone else's newer save is refused.
    base_updated_at: datetime | None = None


def _out(day: date, row: FocsDay | None, record: dict, db: Db) -> dict:
    who = db.get(User, row.updated_by).full_name if row else None
    return {"day": day.isoformat(), "saved": row is not None, "record": record, "computed": focs.compute(record),
            "updated_at": row.updated_at.isoformat() if row else None, "updated_by": who}


def _record_for(db: Db, day: date) -> tuple[FocsDay | None, dict]:
    row = db.execute(select(FocsDay).where(FocsDay.day == day)).scalar_one_or_none()
    if row is not None:
        return row, row.data
    before = db.execute(select(FocsDay).where(FocsDay.day < day).order_by(FocsDay.day.desc()).limit(1)).scalar_one_or_none()
    return None, focs.next_day_from(before.data) if before else focs.default_record()


@router.get("/days")
def list_days(db: Db, user: User = require("focs.view")):
    rows = db.execute(select(FocsDay).order_by(FocsDay.day.desc()).limit(400)).scalars().all()
    return [{"day": r.day.isoformat(), "flights": sum(1 for f in r.data["flights"] if f.get("from")),
             "updated_at": r.updated_at.isoformat()} for r in rows]


@router.get("/days/{day}")
def get_day(day: date, db: Db, user: User = require("focs.view")):
    row, record = _record_for(db, day)
    return _out(day, row, record, db)


@router.put("/days/{day}")
def save_day(day: date, body: SaveIn, db: Db, user: User = require("focs.edit")):
    row = db.execute(select(FocsDay).where(FocsDay.day == day).with_for_update()).scalar_one_or_none()
    if row is not None and body.base_updated_at is not None and row.updated_at > body.base_updated_at:
        who = db.get(User, row.updated_by).full_name
        raise HTTPException(409, f"{who} saved this day at {row.updated_at:%H:%M} after you opened it. Reload the day to see "
                                 "their changes, then make yours again.")
    data = body.record.plain()
    if row is None:
        row = FocsDay(day=day, data=data, updated_by=user.id)
        db.add(row)
    else:
        row.data = data
        row.updated_by = user.id
        row.updated_at = func.now()
    db.flush()
    db.refresh(row)
    audit(db, user, "focs.saved", "focs_day", row.id, day=day.isoformat(),
          flights=sum(1 for f in data["flights"] if f.get("from")))
    return _out(day, row, row.data, db)


@router.post("/parse")
async def parse_upload(db: Db, file: UploadFile = File(...), user: User = require("focs.edit")):
    """Read a workbook in the FOCS format. Nothing is saved: the page shows it for checking first."""
    data = await read_upload(file, "xlsx")
    try:
        day, record = focs.parse(data)
    except focs.NotFocsFormat as e:
        raise HTTPException(422, str(e)) from None
    except Exception:
        raise HTTPException(422, "The workbook could not be read. Save it as .xlsx and try again.") from None
    parsed = Record.model_validate(record)
    return {"day": day or None, "record": parsed.plain(), "computed": focs.compute(parsed.plain()), "file_name": file.filename}


@router.get("/days/{day}/excel")
def download(day: date, db: Db, user: User = require("focs.view")):
    _, record = _record_for(db, day)
    return Response(focs.build(day, record), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="FOCS-{day.isoformat()}.xlsx"'})


# ---- Main calculation: the month's ground time / slot utilisation report, and the Dubai check ----

def _slot_month(month: str) -> date:
    try:
        y, m = (int(x) for x in month.split("-")[:2])
        return date(y, m, 1)
    except ValueError:
        raise HTTPException(422, "Month must be YYYY-MM") from None


def _slot_result(db: Db, m: date) -> dict:
    rec = db.execute(select(SlotMonth).where(SlotMonth.month == m)).scalar_one_or_none()
    rows = rec.rows if rec else []
    if rec and slot_report.with_ids(rows):       # rows saved before each row had an id
        rec.rows = [dict(r) for r in rows]
        db.flush()
    worked = slot_report.compute(rows)
    names = {}
    if rec:
        u = db.get(User, rec.updated_by)
        names = {"updated_by": u.full_name if u else "", "updated_at": rec.updated_at.isoformat()}
    return {"month": m.isoformat(), "rows": [{**r, **c} for r, c in zip(rows, worked)], "file_name": rec.file_name if rec else "",
            "warnings": rec.warnings if rec else [], **names, "dubai": slot_report.dubai(db, rows)}


@router.get("/slot")
def slot_months(db: Db, user: User = require("focs.view")):
    return [{"month": r.month.isoformat(), "rows": len(r.rows), "file_name": r.file_name}
            for r in db.execute(select(SlotMonth).order_by(SlotMonth.month.desc())).scalars()]


@router.get("/slot/{month}")
def slot_get(month: str, db: Db, user: User = require("focs.view")):
    return _slot_result(db, _slot_month(month))


@router.post("/slot/{month}/import")
async def slot_import(month: str, db: Db, file: UploadFile = File(...), user: User = require("focs.edit")):
    """The month's slot report workbook: its rows of that month replace the month's rows."""
    m = _slot_month(month)
    data = await read_upload(file, "xlsx")
    try:
        rows, warnings = slot_report.parse(data)
    except slot_report.SlotError as e:
        raise HTTPException(422, str(e)) from None
    prefix = m.isoformat()[:7]
    other = sorted({r["date"][:7] for r in rows if not r["date"].startswith(prefix)})
    kept = [r for r in rows if r["date"].startswith(prefix)]
    if not kept:
        raise HTTPException(422, f"The file has no flights in {m:%B %Y}" + (f" (it has {', '.join(other)})" if other else "") + ".")
    if other:
        warnings.append(f"{len(rows) - len(kept)} row(s) of other months ({', '.join(other)}) left out")
    rec = db.execute(select(SlotMonth).where(SlotMonth.month == m)).scalar_one_or_none()
    if rec is None:
        rec = SlotMonth(month=m, rows=kept, updated_by=user.id)
        db.add(rec)
    rec.rows, rec.warnings, rec.file_name, rec.updated_by = kept, warnings[:50], (file.filename or "")[:200], user.id
    rec.updated_at = datetime.now().astimezone()
    db.flush()
    audit(db, user, "slot.imported", "slot_month", m.isoformat(), month=m.isoformat(), rows=len(kept), file=file.filename)
    return _slot_result(db, m)


@router.delete("/slot/{month}")
def slot_clear(month: str, db: Db, user: User = require("focs.edit")):
    m = _slot_month(month)
    rec = db.execute(select(SlotMonth).where(SlotMonth.month == m)).scalar_one_or_none()
    if rec is None:
        raise HTTPException(404, "Nothing is imported for this month.")
    audit(db, user, "slot.cleared", "slot_month", m.isoformat(), month=m.isoformat(), rows=len(rec.rows), file=rec.file_name)
    db.delete(rec)
    db.flush()
    return _slot_result(db, m)


@router.get("/slot/{month}/excel")
def slot_excel(month: str, db: Db, user: User = require("focs.view")):
    m = _slot_month(month)
    rec = db.execute(select(SlotMonth).where(SlotMonth.month == m)).scalar_one_or_none()
    data = slot_report.build(rec.rows if rec else [])
    return Response(data, media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="GROUND_TIME_SLOT_UTILIZATION_{m:%b_%Y}.xlsx"'})


class SlotSave(BaseModel):
    rows: list[dict] = Field(max_length=3000)
    updated_at: str | None = None      # as loaded: refused if someone saved the month since


@router.put("/slot/{month}")
def slot_save(month: str, body: SlotSave, db: Db, user: User = require("focs.edit")):
    """Every box of the month as edited on the page; each change goes in the edit log."""
    m = _slot_month(month)
    rec = db.execute(select(SlotMonth).where(SlotMonth.month == m)).scalar_one_or_none()
    if rec is None:
        raise HTTPException(404, "Upload the month's slot report first.")
    try:
        loaded = datetime.fromisoformat(body.updated_at) if body.updated_at else None
    except ValueError:
        loaded = None
    if loaded is not None and rec.updated_at != loaded:     # compared as moments: the time zone it is written in does not matter
        raise HTTPException(409, "Someone saved this month since you opened it. Reload to see their changes, then edit again.")
    rows, errors = slot_report.clean_rows(body.rows, m)
    if errors:
        raise HTTPException(422, {"message": f"{len(errors)} box(es) need attention. Nothing was saved.", "row_errors": errors[:200]})
    diff = slot_report.changes(rec.rows, rows)
    if not diff:
        return _slot_result(db, m)
    rec.rows, rec.updated_by = rows, user.id
    rec.updated_at = datetime.now().astimezone()
    db.flush()
    audit(db, user, "slot.edited", "slot_month", m.isoformat(), month=m.isoformat(), changes=diff[:500], count=len(diff))
    return _slot_result(db, m)


@router.get("/slot/{month}/log")
def slot_log(month: str, db: Db, user: User = require("focs.view")):
    """The month's edit log: uploads, clears and every box changed on the page, newest first."""
    from ..models import AuditLog
    m = _slot_month(month)
    out = []
    for a in db.execute(select(AuditLog).where(AuditLog.entity_type == "slot_month", AuditLog.entity_id == m.isoformat())
                        .order_by(AuditLog.at.desc()).limit(300)).scalars():
        base = {"at": a.at.isoformat(), "by": a.actor_email}
        if a.action == "slot.edited":
            out += [{**base, "action": "edited", **c} for c in a.detail.get("changes", [])]
        else:
            out.append({**base, "action": a.action.split(".")[1], "row": "", "field": "", "from": "",
                        "to": f"{a.detail.get('file') or ''} ({a.detail.get('rows')} rows)"})
    return out
