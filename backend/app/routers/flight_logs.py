import re
from collections import defaultdict
import io
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import JSONResponse
from openpyxl import Workbook
from openpyxl.styles import Font
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from ..deps import CurrentUser, Db, audit, ensure_scope, has_capability, require, scoped
from ..models import Contract, FlightLog, FlightService, ImportBatch, RateVersion, ServiceType, Station, User
from ..services import costing, flights, invoice as invoices
from ..storage import read_upload, sha256

router = APIRouter(prefix="/flight-logs", tags=["flight-logs"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _station(db, user: User, station_id: uuid.UUID) -> Station:
    ensure_scope(user, station_id)
    station = db.get(Station, station_id)
    if station is None:
        raise HTTPException(404, "Not found")
    return station


def _station_payload(station: Station, op_date: date) -> dict[str, Any]:
    tz = ZoneInfo(station.timezone)
    offset = datetime.combine(op_date, datetime.min.time(), tzinfo=tz).utcoffset() or timedelta(0)
    minutes = int(offset.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    return {"id": str(station.id), "code": station.code, "name": station.name, "timezone": station.timezone,
            "utc_offset": f"UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}",
            "local_today": flights.local_today(station).isoformat(), "record_times": station.record_times}


def _rows_error(row_errors: list[dict[str, Any]]) -> JSONResponse:
    n = len({e["index"] for e in row_errors})
    return JSONResponse({"detail": f"{n} row(s) need attention. Nothing was saved; your entries are unchanged.",
                         "row_errors": row_errors}, status_code=422)


MAX_PERIOD_DAYS = 92


def _with_cost(book: costing.RateBook, log: FlightLog) -> dict[str, Any]:
    row = flights.serialize(log)
    cost = costing.cost_flight(book, log)
    row["amount"] = costing.total_label(cost)
    row["amount_complete"] = cost["complete"]
    row["amount_draft"] = cost["uses_draft_rates"]
    totals: dict[str, Decimal] = {}
    for g in cost["by_contract"]:
        totals[g["currency"]] = totals.get(g["currency"], Decimal(0)) + Decimal(g["total"])
    row["cost_totals"] = {cur: f"{v:.2f}" for cur, v in totals.items()}
    return row


@router.get("")
def list_period(station_id: uuid.UUID, db: Db, date_from: date | None = None, date_to: date | None = None,
                operating_date: date | None = None, q: str = Query("", max_length=200),
                user: User = require("flight_log.view")):
    """Flights of a station in a period (by the station's date), optionally only one flight number."""
    station = _station(db, user, station_id)
    today = flights.local_today(station)
    date_from = date_from or operating_date or today
    date_to = date_to or operating_date or date_from
    if date_to < date_from or (date_to - date_from).days > MAX_PERIOD_DAYS:
        raise HTTPException(422, f"Choose a period of at most {MAX_PERIOD_DAYS} days")
    query = select(FlightLog).where(FlightLog.station_id == station_id,
                                    FlightLog.operating_date.between(date_from, date_to))
    # One or more flight numbers, separated by commas or spaces: H9541, H9542
    wanted = [w for w in re.split(r"[^A-Z0-9]+", q.upper()) if w][:30]
    if wanted:
        query = query.where(or_(*[FlightLog.flight_number.contains(w) for w in wanted]))
    rows = db.execute(query.order_by(FlightLog.operating_date, FlightLog.scheduled_at, FlightLog.flight_number,
                                     FlightLog.movement)).scalars().all()
    book = costing.RateBook(db, station.id, date_from, date_to, include_drafts=True)
    on = min(date_to, today)
    return {"station": _station_payload(station, on), "date_from": date_from.isoformat(), "date_to": date_to.isoformat(),
            "services": flights.station_services(db, station.id, on),
            "adjustments": flights.station_adjustments(db, station.id, on),
            "aircraft": flights.aircraft_list(db),
            "rows": [_with_cost(book, r) for r in rows]}


@router.get("/services")
def contracted_services(station_id: uuid.UUID, on: date, db: Db, user: User = require("flight_log.view")):
    """Services in this station's contracts on a date (each sector has its own list)."""
    station = _station(db, user, station_id)
    return flights.station_services(db, station.id, on)


class BulkIn(BaseModel):
    station_id: uuid.UUID
    operating_date: date | None = None   # earlier clients; each row now carries its own dates
    rows: list[dict[str, Any]] = Field(max_length=300)


def _audit_saved(db, user: User, station: Station, edits: list[dict[str, Any]], how: str) -> None:
    for e in edits:
        log = e["log"]
        if e.get("created"):
            audit(db, user, "flight_log.created", "flight_log", log.id, station.id, flight=log.flight_number,
                  movement=log.movement, date=log.operating_date, via=how)
        else:
            audit(db, user, "flight_log.edited", "flight_log", log.id, station.id, flight=log.flight_number,
                  movement=log.movement, date=log.operating_date, reason=e["reason"], was_status=e["was_status"],
                  changes=e["changes"], via=how)


@router.put("/bulk")
def save_bulk(body: BulkIn, db: Db, user: User = require("flight_log.edit")):
    station = _station(db, user, body.station_id)
    saved, row_errors, edits = flights.save_rows(db, user, station, body.rows, by_natural_key=False)
    if row_errors:
        return _rows_error(row_errors)
    _audit_saved(db, user, station, edits, "grid")
    book = costing.RateBook(db, station.id, min(l.operating_date for l in saved) if saved else date.today(),
                            max(l.operating_date for l in saved) if saved else date.today(), include_drafts=True)
    return {"rows": [_with_cost(book, r) for r in saved]}


def _transient(db, station: Station, row: dict[str, Any]) -> tuple[FlightLog | None, list[dict[str, str]]]:
    """A flight as it is being entered, not saved: for working out its amounts."""
    types = {s.code: s for s in db.execute(select(ServiceType)).scalars()}
    cache: dict[date, Any] = {}

    def vendors_on(day: date):
        if day not in cache:
            cache[day] = flights.vendor_map(db, station.id, day)
        return cache[day]

    clean, errors = flights.validate_row(row, station, types, vendors_on, flights.aircraft_map(db))
    if clean["operating_date"] is None:
        return None, errors
    services = clean.pop("services")
    log = FlightLog(**{k: v for k, v in clean.items() if hasattr(FlightLog, k)})
    log.services = [FlightService(service_code=c, **v) for c, v in services.items()]
    return log, errors


def _detach(log: FlightLog) -> None:
    for s in list(log.services):   # keep the transient objects out of the session
        s.flight_log = None


class InvoiceIn(BaseModel):
    station_id: uuid.UUID
    ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    row: dict[str, Any] | None = None    # one flight as it is being entered
    rows: list[dict[str, Any]] | None = Field(default=None, max_length=50)   # several, e.g. both legs of a round trip


def _saved_logs(db, station: Station, ids: list[uuid.UUID]) -> list[FlightLog]:
    logs = list(db.execute(select(FlightLog).where(FlightLog.station_id == station.id, FlightLog.id.in_(ids or [uuid.uuid4()]))
                           .order_by(FlightLog.operating_date, FlightLog.flight_number)).scalars())
    if len(logs) != len(set(ids)):
        raise HTTPException(404, "Some of these flights were not found at this station; reload the list")
    return logs


@router.post("/invoice")
def invoice_view(body: InvoiceIn, db: Db, user: User = require("costs.view")):
    """The expected charges laid out like the handling agent's invoice: for the flights chosen, or for
    one flight as it is being entered."""
    station = _station(db, user, body.station_id)
    if body.row is not None or body.rows:
        logs, errors = [], []
        for raw in ([body.row] if body.row is not None else body.rows or []):
            log, errs = _transient(db, station, raw)
            errors += errs
            if log is not None:
                logs.append(log)
        if not logs:
            return {"errors": errors, "invoice": None}
        data = invoices.build(db, station, logs)
        for log in logs:
            _detach(log)
        return {"errors": errors, "invoice": data}
    if not body.ids:
        raise HTTPException(422, "Choose at least one flight")
    return {"errors": [], "invoice": invoices.build(db, station, _saved_logs(db, station, body.ids))}


@router.get("/invoice.pdf")
def invoice_pdf(station_id: uuid.UUID, ids: str, db: Db, user: User = require("costs.view")):
    station = _station(db, user, station_id)
    try:
        wanted = [uuid.UUID(x) for x in ids.split(",") if x.strip()][:500]
    except ValueError:
        raise HTTPException(422, "Bad flight list") from None
    if not wanted:
        raise HTTPException(422, "Choose at least one flight")
    logs = _saved_logs(db, station, wanted)
    data = invoices.build(db, station, logs)
    name = f"charges-{station.code}-{logs[0].operating_date}" + ("" if len(logs) == 1 else f"-to-{logs[-1].operating_date}")
    if len(logs) == 1:
        name += f"-{logs[0].flight_number}"
    return Response(invoices.pdf(data), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})


class PreviewIn(BaseModel):
    station_id: uuid.UUID
    row: dict[str, Any]


@router.post("/preview-cost")
def preview_cost(body: PreviewIn, db: Db, user: User = require("flight_log.view")):
    """Amounts for a flight as it is being entered (nothing is saved). Draft rates are used, and
    marked, where the contract team has not approved the rate yet."""
    station = _station(db, user, body.station_id)
    log, errors = _transient(db, station, body.row)
    if log is None:
        return {"errors": errors, "cost": None}
    book = costing.RateBook(db, station.id, log.operating_date, log.operating_date, include_drafts=True)
    cost = costing.cost_flight(book, log)
    cost["total"] = costing.total_label(cost)
    _detach(log)
    return {"errors": errors, "cost": cost}


class IdsIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=300)


def _locked(db, user: User, ids: list[uuid.UUID]) -> list[FlightLog]:
    logs = db.execute(scoped(select(FlightLog).where(FlightLog.id.in_(ids)), FlightLog.station_id, user)
                      .with_for_update()).scalars().all()
    if len(logs) != len(set(ids)):
        raise HTTPException(404, "One or more records were not found")
    return list(logs)


def _missing_times(logs: list[FlightLog]) -> list[str]:
    return [f"{l.flight_number} {l.movement}: actual time is required" for l in logs
            if l.station.record_times and l.actual_at is None]


@router.post("/submit")
def submit(body: IdsIn, db: Db, user: User = require("flight_log.edit")):
    """Station staff send records to the sector manager for verification."""
    logs = _locked(db, user, body.ids)
    pending = [l for l in logs if l.status in ("DRAFT", "RETURNED")]
    problems = _missing_times(pending)
    if problems:
        raise HTTPException(422, {"message": "Cannot submit yet", "problems": problems})
    now = datetime.now(timezone.utc)
    for log in pending:
        log.status, log.submitted_at, log.submitted_by, log.return_reason = "SUBMITTED", now, user.id, None
        log.version += 1
        audit(db, user, "flight_log.submitted", "flight_log", log.id, log.station_id, flight=log.flight_number)
    return {"rows": [flights.serialize(r) for r in logs]}


class VerifyIn(IdsIn):
    # The person who checked the services; typed at the station. Optional for a sector manager
    # verifying under their own sign-in.
    verified_by_name: str = Field("", max_length=80)


@router.post("/verify")
def verify(body: VerifyIn, db: Db, user: User = require("flight_log.verify")):
    """Confirm the services recorded for each flight: the quantities used and the services marked
    not used. The station types the name of the person who verified."""
    name = " ".join(body.verified_by_name.split())
    if len(name) < 2:
        raise HTTPException(422, "Type the name of the person who verified")
    logs = _locked(db, user, body.ids)
    pending = [l for l in logs if l.status != "VERIFIED"]
    problems = _missing_times(pending)
    if problems:
        raise HTTPException(422, {"message": "Cannot verify yet", "problems": problems})
    now = datetime.now(timezone.utc)
    for log in pending:
        if log.submitted_at is None:
            log.submitted_at, log.submitted_by = now, user.id
        log.status, log.verified_by, log.verified_at, log.return_reason = "VERIFIED", user.id, now, None
        log.verified_by_name = name
        log.version += 1
        audit(db, user, "flight_log.verified", "flight_log", log.id, log.station_id, flight=log.flight_number,
              verified_by_name=name, used={s.service_code: str(s.quantity) for s in log.services if not s.not_used},
              not_used=[s.service_code for s in log.services if s.not_used])
    return {"rows": [flights.serialize(r) for r in logs]}


class ReturnIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


@router.post("/{log_id}/return")
def return_to_station(log_id: uuid.UUID, body: ReturnIn, db: Db, user: User = require("flight_log.return")):
    log = db.execute(select(FlightLog).where(FlightLog.id == log_id).with_for_update()).scalar_one_or_none()
    if log is None:
        raise HTTPException(404, "Not found")
    ensure_scope(user, log.station_id)
    if log.status not in ("SUBMITTED", "VERIFIED"):
        raise HTTPException(409, "Only a submitted or verified record can be returned")
    was_verified = log.status == "VERIFIED"
    log.status, log.return_reason, log.verified_by, log.verified_at = "RETURNED", body.reason.strip(), None, None
    log.verified_by_name = ""
    log.version += 1
    audit(db, user, "flight_log.returned", "flight_log", log.id, log.station_id, reason=body.reason.strip(),
          was_verified=was_verified)
    return flights.serialize(log)


@router.delete("/{log_id}", status_code=204)
def delete_draft(log_id: uuid.UUID, db: Db, user: User = require("flight_log.edit")):
    log = db.get(FlightLog, log_id)
    if log is None:
        raise HTTPException(404, "Not found")
    ensure_scope(user, log.station_id)
    if log.status != "DRAFT":
        raise HTTPException(409, "Only a draft can be deleted")
    audit(db, user, "flight_log.deleted", "flight_log", log.id, log.station_id, flight=log.flight_number,
          movement=log.movement, date=log.operating_date)
    db.delete(log)
    return Response(status_code=204)


PAX_SPLIT_STATIONS = ("KTM", "PHH")      # stations that record passengers as Nepali / foreigner / transit / infant
SAARC_STATIONS = ("DAC",)              # stations that record passengers as SAARC / outside SAARC / infant


@router.get("/export")
def export(station_id: uuid.UUID, db: Db, date_from: date = Query(...), date_to: date = Query(...),
           kind: str = Query("", pattern="^(|AIRPORT|GROUND_HANDLING)$"), user: User = require("flight_log.view")):
    """The period's flights with the services used. With kind, only the services, not-used list and amount of
    that invoice (the airport's or the ground handler's) are exported."""
    station = _station(db, user, station_id)
    if date_to < date_from or (date_to - date_from).days > 92:
        raise HTTPException(422, "Choose a range of at most 92 days")
    logs = db.execute(select(FlightLog).where(
        FlightLog.station_id == station_id, FlightLog.operating_date.between(date_from, date_to))
        .order_by(FlightLog.operating_date, FlightLog.scheduled_at)).scalars().all()
    used_codes = {s.service_code for l in logs for s in l.services}
    # The station's already-selected services always have a column, even when no flight of the period used them.
    station_codes = set(db.execute(select(RateVersion.service_code).join(Contract, Contract.id == RateVersion.contract_id)
                                   .where(Contract.station_id == station.id, RateVersion.status != "RETIRED")).scalars())
    used_codes |= set(db.execute(select(ServiceType.code).where(ServiceType.preselected.is_(True))).scalars()) & station_codes
    book = costing.RateBook(db, station.id, date_from, date_to, include_drafts=True)
    only: set[str] | None = None        # contract references of the chosen invoice
    if kind:
        chosen = [c for c in db.execute(select(Contract).where(Contract.station_id == station.id)).scalars() if c.invoice_kind == kind]
        only = {c.reference for c in chosen}
        in_kind = set(db.execute(select(RateVersion.service_code).where(RateVersion.contract_id.in_([c.id for c in chosen]))).scalars())
        used_codes &= in_kind
    services = [s for s in db.execute(select(ServiceType).order_by(ServiceType.sort_order, ServiceType.code)).scalars()
                if s.code in used_codes]
    # Charges per departing passenger (ADF, PFC, PSSF at Doha; PSC and the like elsewhere): a flight with no quantity
    # entered shows its Total POB.
    per_pax = {s.code for s in services if s.preselected and "passenger" in s.unit.lower()
               and "depart" in f"{s.name} {s.unit}".lower()}
    wb = Workbook()
    ws = wb.active
    ws.title = station.code if not kind else f"{station.code} {'airport' if kind == 'AIRPORT' else 'ground handling'}"
    # The same columns as the flight log on screen: passengers by nationality where they are recorded (Kathmandu,
    # Pokhara), SAARC / outside SAARC at Dhaka, and no MTOW (it comes from the aircraft, not the flight).
    if station.code in SAARC_STATIONS:
        pax_cols = ["Total POB", "SAARC", "Outside SAARC", "Infant"]
    elif station.code in PAX_SPLIT_STATIONS:
        pax_cols = ["Nepali", "Foreigner", "Transit (DT)", "Infant", "Total POB"]
    else:
        pax_cols = ["Total POB"]
    columns = ["Station", "Station date", "Status", "Flight", "Movement", "Departure date", "Arrival date", "Departure from",
               "Arrival in", "Registration", "Aircraft type", "Scheduled (local)", "Actual (local)", "Scheduled (UTC)",
               "Actual (UTC)", *pax_cols, "Cargo in (kg)", "Cargo out (kg)", "Type of flt", "One-leg load", "ATB", "Remarks",
               "Verified by", "Not used", "Amount"]
    keep = list(range(len(columns)))
    ws.append(columns + [s.code for s in services])

    def safe(v: str) -> str:
        return "'" + v if v[:1] in "=+-@" else v

    def number(v: str) -> float | None:
        return float(v) if v else None

    money: dict[str, Decimal] = defaultdict(Decimal)        # the period's amount, per currency
    for log in logs:
        r = _with_cost(book, log)
        cost = costing.cost_flight(book, log)
        if only is not None:
            cost = {**cost, "by_contract": [g for g in cost["by_contract"] if g["contract"] in only]}
            r["amount"] = costing.total_label(cost)
        for g in cost["by_contract"]:
            money[g["currency"]] += Decimal(g["total"])
            r["not_used"] = [c for c in r["not_used"] if c in used_codes]
        outside = number(r["pax_transit"]) or 0
        saarc = (number(r["pax_saarc"]) if r.get("pax_saarc") else number(r["pax_pob"]) - outside) \
            if r["pax_pob"] and r["movement"] == "DEP" else None
        pax = {"Nepali": number(r["pax_nepali"]), "Foreigner": number(r["pax_foreign"]), "Transit (DT)": number(r["pax_transit"]),
               "Infant": r["pax_infant"], "Total POB": number(r["pax_pob"]), "SAARC": saarc,
               "Outside SAARC": number(r["pax_transit"])}
        row = ([station.code, r["operating_date"], r["status"], r["flight_number"], r["movement"],
                   r["departure_date"] or None, r["arrival_date"] or None, r["route_from"], r["route_to"],
                   r["aircraft_reg"], r["aircraft_type"], r["scheduled_local"], r["actual_local"], r["scheduled_utc"],
                   r["actual_utc"], *[pax[c] for c in pax_cols],
                   number(r["cargo_in_kg"]), number(r["cargo_out_kg"]),
                   {"SCHEDULE": "Schedule", "CHARTER": "Charter", "VIP": "VIP"}[r["flight_type"]],
                   "Yes" if r["one_leg_load"] else "No",
                   {"": "", "NO_LOAD": "No load change", "LOAD": "Load changed"}[r["atb"]], safe(r["remarks"]),
                   safe(r["verified_by_name"]), ", ".join(r["not_used"]), r["amount"]])
        def used(code: str) -> float | None:
            q = float(r["services"][code]) if code in r["services"] else None
            if code in per_pax and not q and code not in r["not_used"] and r["pax_pob"]:
                return float(r["pax_pob"])
            return q
        ws.append([row[i] for i in keep] + [used(s.code) for s in services])
    # Last row: the period's total use of each service, passengers and cargo, and the amount.
    if logs:
        last = ws.max_row
        header = [c.value for c in ws[1]]
        summed = {"Nepali", "Foreigner", "Transit (DT)", "Infant", "Total POB", "SAARC", "Outside SAARC", "Cargo in (kg)", "Cargo out (kg)"}
        total: list[Any] = []
        for col, name in enumerate(header, start=1):
            if col == 1:
                total.append(f"Total, {len(logs)} flight(s)")
            elif name in summed or col > len(keep):
                total.append(sum(v for (v,) in ws.iter_rows(min_row=2, max_row=last, min_col=col, max_col=col, values_only=True)
                                 if isinstance(v, (int, float))))
            elif name == "Amount":
                total.append(" + ".join(f"{cur} {amt:,.2f}" for cur, amt in money.items()))
            else:
                total.append(None)
        ws.append(total)
        for cell in ws[ws.max_row]:
            cell.font = Font(bold=True)
    buf = io.BytesIO()
    wb.save(buf)
    audit(db, user, "flight_log.exported", "station", station.id, station.id, date_from=date_from, date_to=date_to, rows=len(logs),
          kind=kind or "all")
    suffix = {"": "", "AIRPORT": "-airport", "GROUND_HANDLING": "-ground-handling"}[kind]
    return Response(buf.getvalue(), media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="flight-log-{station.code}{suffix}-{date_from}-{date_to}.xlsx"',
        "Cache-Control": "private, no-store"})


@router.get("/import/template")
def template(db: Db, station_id: uuid.UUID, operating_date: date | None = None, user: User = require("flight_log.view")):
    station = _station(db, user, station_id)
    codes = [s["code"] for s in flights.station_services(db, station.id, operating_date or flights.local_today(station))]
    return Response(flights.build_template(codes, station.code), media_type=XLSX,
                    headers={"Content-Disposition": 'attachment; filename="flight-log-template.xlsx"'})


def _default_dates(rows: list[dict[str, Any]], operating_date: date | None) -> None:
    """Rows without any date take the date chosen for the import."""
    if operating_date is None:
        return
    for row in rows:
        if not row.get("departure_date") and not row.get("arrival_date"):
            row["departure_date"] = row["arrival_date"] = operating_date.isoformat()


@router.post("/import/preview")
async def import_preview(db: Db, station_id: uuid.UUID = Form(...), operating_date: date | None = Form(None),
                         file: UploadFile = File(...), user: User = require("flight_log.edit")):
    """Parse and validate only. Nothing is written."""
    station = _station(db, user, station_id)
    data = await read_upload(file, "xlsx")
    types = {s.code: s for s in db.execute(select(ServiceType)).scalars()}
    try:
        rows, problems = flights.parse_workbook(data, list(types))
    except Exception:
        raise HTTPException(422, "The workbook could not be read. Save it as .xlsx and try again.") from None
    _default_dates(rows, operating_date)
    cache: dict[date, Any] = {}

    def vendors_on(day: date):
        if day not in cache:
            cache[day] = flights.vendor_map(db, station.id, day)
        return cache[day]

    aircraft = flights.aircraft_map(db)
    validated = [flights.validate_row(row, station, types, vendors_on, aircraft) for row in rows]
    dates = {c["operating_date"] for c, _ in validated if c["operating_date"]}
    existing = {(l.operating_date, l.flight_number, l.movement): l for l in db.execute(select(FlightLog).where(
        FlightLog.station_id == station.id, FlightLog.operating_date.in_(dates or [date.min]))).scalars()}
    out, seen = [], set()
    for row, (clean, errors) in zip(rows, validated):
        key = (clean["operating_date"], clean["flight_number"], clean["movement"])
        current = existing.get(key)
        action = "update" if current else "create"
        if all(key) and key in seen:
            errors.append({"field": "flight_number", "message": f"{key[1]} {key[2]} on {key[0]} appears more than once in the file"})
        seen.add(key)
        out.append({"excel_row": row["excel_row"], "values": row, "errors": errors,
                    "action": "error" if errors else action})
    return {"file_name": file.filename, "file_sha256": sha256(data), "problems": problems, "rows": out,
            "valid": sum(1 for r in out if not r["errors"]), "invalid": sum(1 for r in out if r["errors"])}


class ImportCommitIn(BaseModel):
    station_id: uuid.UUID
    operating_date: date | None = None
    idempotency_key: str = Field(min_length=8, max_length=80)
    rows: list[dict[str, Any]] = Field(min_length=1, max_length=flights.MAX_IMPORT_ROWS)


@router.post("/import/commit")
def import_commit(body: ImportCommitIn, db: Db, user: User = require("flight_log.edit")):
    station = _station(db, user, body.station_id)
    previous = db.execute(select(ImportBatch).where(
        ImportBatch.station_id == station.id, ImportBatch.idempotency_key == body.idempotency_key)).scalar_one_or_none()
    if previous is not None:  # a retry of an import that already went through
        return {**previous.result, "replayed": True}
    _default_dates(body.rows, body.operating_date)
    saved, row_errors, edits = flights.save_rows(db, user, station, body.rows, by_natural_key=True,
                                                 default_reason="Updated by an Excel import")
    if row_errors:
        return _rows_error(row_errors)
    _audit_saved(db, user, station, edits, "import")
    days = sorted({l.operating_date for l in saved})
    result = {"imported": len(saved), "date_from": days[0].isoformat() if days else None,
              "date_to": days[-1].isoformat() if days else None}
    db.add(ImportBatch(station_id=station.id, idempotency_key=body.idempotency_key, row_count=len(saved),
                       result=result, created_by=user.id))
    audit(db, user, "flight_log.imported", "station", station.id, station.id, rows=len(saved))
    return {**result, "replayed": False}
