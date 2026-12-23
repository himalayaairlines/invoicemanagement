"""Validation and persistence for station flight-log rows (grid save and Excel import share this)."""
import io
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable
from zoneinfo import ZoneInfo

from openpyxl import Workbook, load_workbook
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..models import Aircraft, Contract, FlightLog, FlightService, RateAdjustment, RateVersion, ServiceType, Station, User
from . import transit_check

FLIGHT_RE = re.compile(r"^[A-Z0-9]{2}[0-9]{1,4}[A-Z]?$")
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):?([0-5]\d)$")
BASE_COLUMNS = [
    ("flight_number", "Flight"), ("departure_date", "Departure date"), ("arrival_date", "Arrival date"),
    ("route_from", "Departure from"), ("route_to", "Arrival in"), ("aircraft_reg", "Registration"),
    ("aircraft_type", "Aircraft type"), ("scheduled_local", "Scheduled (local)"), ("actual_local", "Actual (local)"),
    ("pax_nepali", "Nepali"), ("pax_foreign", "Foreigner"), ("pax_transit", "Transit (DT)"), ("pax_infant", "Infant"),
    ("pax_pob", "Total POB"),
    ("cargo_in_kg", "Cargo in (kg)"), ("cargo_out_kg", "Cargo out (kg)"),
    ("flight_type", "Type of flt"), ("mtow_kg", "MTOW (kg)"), ("one_leg_load", "One-leg load"), ("promo_period", "GBIA/PKR promotion"), ("atb", "ATB"),
    ("remarks", "Remarks"),
]
REQUIRED_COLUMNS = ("flight_number", "route_from", "route_to")
# Earlier column names still accepted in an import
OLD_LABELS = {"arrival from": "route_from", "departure to": "route_to", "schedule or charter": "flight_type",
              "cargo (kg)": "cargo_in_kg", "nepalese passengers": "pax_nepali", "foreign passengers": "pax_foreign",
              # Dhaka: passengers connecting outside SAARC are held as the transit passengers
              "outside saarc": "pax_transit", "saarc": "pax_saarc"}
FLIGHT_TYPES = {"SCHEDULE": "SCHEDULE", "S": "SCHEDULE", "SCHEDULED": "SCHEDULE", "SCH": "SCHEDULE",
                "CHARTER": "CHARTER", "C": "CHARTER", "CHT": "CHARTER", "NON-SCHEDULED": "CHARTER", "AD-HOC": "CHARTER",
                "VIP": "VIP", "VVIP": "VIP"}
ATB_VALUES = {"": "", "NO": "", "NONE": "", "NO_LOAD": "NO_LOAD", "NO LOAD": "NO_LOAD", "WITHOUT LOAD CHANGE": "NO_LOAD",
              "LOAD": "LOAD", "WITH LOAD CHANGE": "LOAD"}
YES = {"Y", "YES", "TRUE", "1", "ON"}
NO = {"", "N", "NO", "FALSE", "0", "OFF"}
AIRPORT_RE = re.compile(r"^[A-Z]{3,4}$")
MAX_IMPORT_ROWS = 500
MAX_DAYS_APART = 2   # departure and arrival dates of one segment


def local_today(station: Station) -> date:
    return datetime.now(ZoneInfo(station.timezone)).date()


def _parse_time(value: str) -> time | None:
    m = TIME_RE.match(value)
    return time(int(m.group(1)), int(m.group(2))) if m else None


def _to_utc(day: date, t: time, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, t, tzinfo=tz).astimezone(timezone.utc)


def contracts_on(db: Session, station_id: uuid.UUID, on: date) -> list[uuid.UUID]:
    """The station's contract of each vendor on a date: the one in force, else, after its end date with no new contract
    yet, the vendor's latest one, which goes on applying (as its rates do) until a new contract is entered."""
    current: list[uuid.UUID] = []
    ended: dict[uuid.UUID, Contract] = {}
    for c in db.execute(select(Contract).where(Contract.station_id == station_id, Contract.active.is_(True),
                                               Contract.valid_from <= on)).scalars():
        if c.valid_to is None or c.valid_to >= on:
            current.append(c.id)
        elif c.vendor_id not in ended or c.valid_to > ended[c.vendor_id].valid_to:
            ended[c.vendor_id] = c
    have = {db.get(Contract, i).vendor_id for i in current}
    return current + [c.id for v, c in ended.items() if v not in have]


def _in_force(db: Session, station_id: uuid.UUID, on: date) -> tuple:
    ids = contracts_on(db, station_id, on) or [uuid.uuid4()]
    return (Contract.id.in_(ids), RateVersion.status != "RETIRED")


def station_services(db: Session, station_id: uuid.UUID, on: date) -> list[dict[str, Any]]:
    """Services this station can log on this date: every service in one of its contracts that is in
    force on that date. Each sector therefore sees its own agreement's services and nothing else.
    Rate dates do not matter here: a service stays in the list for the whole contract period."""
    rows = db.execute(
        select(ServiceType, RateVersion, Contract).join(RateVersion, RateVersion.service_code == ServiceType.code)
        .join(Contract, RateVersion.contract_id == Contract.id).where(*_in_force(db, station_id, on))
        .order_by(ServiceType.sort_order, ServiceType.code)
    ).all()
    fleet = [a.mtow_kg for a in db.execute(select(Aircraft).where(Aircraft.active.is_(True))).scalars() if a.mtow_kg]

    def fit(rate: RateVersion) -> tuple:
        """Which of a service's rate versions describes it best: the one in force on the date, approved
        before draft, and for a rate by aircraft weight the band the airline's aircraft fall in."""
        dated = rate.effective_from <= on and (rate.effective_to is None or rate.effective_to >= on)
        banded = rate.mtow_from_kg is not None or rate.mtow_to_kg is not None
        in_band = not banded or any((rate.mtow_from_kg or 0) <= m <= (rate.mtow_to_kg or 10 ** 9) for m in fleet)
        return (dated, rate.status == "APPROVED", in_band, rate.effective_from)

    out: dict[str, dict[str, Any]] = {}
    best: dict[str, tuple] = {}
    # A rate by aircraft weight: every band in force on the date, so each flight shows its own aircraft's rate.
    bands: dict[str, list[dict[str, Any]]] = {}
    for st, rate, contract in rows:
        if (rate.mtow_from_kg is not None or rate.mtow_to_kg is not None) and fit(rate)[0] and rate.basis == "UNIT":
            bands.setdefault(st.code, []).append({"from": rate.mtow_from_kg, "to": rate.mtow_to_kg,
                                                  "rate": f"{rate.unit_rate.normalize():f}"})
    for st, rate, contract in rows:
        if st.code in best and best[st.code] >= fit(rate):
            continue
        best[st.code] = fit(rate)
        out[st.code] = {
            "code": st.code, "name": st.name, "unit": st.unit, "sgha_section": st.sgha_section, "category": st.category,
            "common": st.common, "aircraft_types": st.aircraft_types, "vendor": contract.vendor.name,
            "contract": contract.reference, "contract_id": str(contract.id), "currency": contract.currency,
            "invoice_kind": contract.invoice_kind,
            "rate_status": rate.status, "on_quotation": rate.on_quotation, "adjustable": st.adjustable,
            "preselected": st.preselected,
            "rate": f"{rate.unit_rate.normalize():f}", "basis": rate.basis, "quantity_from": rate.quantity_from,
            "percent": None if rate.percent is None else f"{rate.percent.normalize():f}",
            "min_quantity": f"{rate.min_quantity.normalize():f}" if rate.min_quantity is not None else None,
            "round_up": rate.round_up, "rate_bands": bands.get(st.code, [])}
    return list(out.values())


def vendor_map(db: Session, station_id: uuid.UUID, on: date) -> dict[str, set[uuid.UUID]]:
    """service_code -> vendors contracted for it at this station on this date."""
    rows = db.execute(
        select(RateVersion.service_code, Contract.vendor_id).join(Contract, RateVersion.contract_id == Contract.id)
        .where(*_in_force(db, station_id, on))
    ).all()
    out: dict[str, set[uuid.UUID]] = {}
    for code, vendor_id in rows:
        out.setdefault(code, set()).add(vendor_id)
    return out


def aircraft_list(db: Session) -> list[dict[str, Any]]:
    """Active aircraft for the flight log: registration, type and the MTOW used for weight-based charges."""
    return [{"registration": a.registration, "aircraft_type": a.aircraft_type, "mtow_kg": a.mtow_kg} for a in db.execute(
        select(Aircraft).where(Aircraft.active.is_(True)).order_by(Aircraft.registration)).scalars()]


def aircraft_map(db: Session) -> dict[str, str]:
    """Active registrations -> aircraft type."""
    return {a.registration: a.aircraft_type for a in db.execute(
        select(Aircraft).where(Aircraft.active.is_(True)).order_by(Aircraft.registration)).scalars()}


def station_adjustments(db: Session, station_id: uuid.UUID, on: date) -> list[dict[str, Any]]:
    """Handling-charge adjustments of the station's contracts in force on a date."""
    ids = contracts_on(db, station_id, on) or [uuid.uuid4()]
    rows = db.execute(select(RateAdjustment, Contract).join(Contract, RateAdjustment.contract_id == Contract.id).where(
        Contract.id.in_(ids)).order_by(RateAdjustment.sort_order)).all()
    return [{"id": str(a.id), "contract_id": str(c.id), "contract": c.reference, "code": a.code, "label": a.label,
             "percent": f"{a.percent.normalize():f}", "condition": a.condition, "active": a.active,
             "source_note": a.source_note} for a, c in rows]


def _text(raw: dict[str, Any], field: str) -> str:
    v = raw.get(field)
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return "" if v is None else str(v).strip()


def _parse_date(value: str) -> date | None:
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d-%b-%Y", "%d %B %Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _kg(raw: dict[str, Any], field: str, err) -> Decimal | None:
    v = _text(raw, field).replace(",", "")
    if not v:
        return None
    try:
        kg = Decimal(v)
        if not kg.is_finite() or kg < 0 or kg > 999999 or kg != kg.quantize(Decimal("0.1")):
            raise InvalidOperation
        return kg
    except InvalidOperation:
        err(field, "Weight in kg, up to 999,999, at most one decimal")
        return None


def validate_row(raw: dict[str, Any], station: Station, service_types: dict[str, ServiceType],
                 vendors_on: Callable[[date], dict[str, set[uuid.UUID]]],
                 aircraft: dict[str, str]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """One flight segment. Whether it is an arrival or a departure at this station comes from
    Departure from / Arrival in; the station's date (operating_date) is the arrival date for an
    arrival and the departure date for a departure."""
    errors: list[dict[str, str]] = []

    def err(field: str, message: str) -> None:
        errors.append({"field": field, "message": message})

    def text(field: str) -> str:
        return _text(raw, field)

    clean: dict[str, Any] = {}
    flight = text("flight_number").upper().replace(" ", "")
    if not flight:
        err("flight_number", "Flight number is required")
    elif not FLIGHT_RE.match(flight):
        err("flight_number", "Use airline code and number, for example H9671")
    clean["flight_number"] = flight

    for field in ("route_from", "route_to"):
        code = text(field).upper()
        if not code:
            err(field, "Required")
        elif not AIRPORT_RE.match(code):
            err(field, "Airport code, for example KTM or DOH")
        clean[field] = code[:4]
    movement = ""
    if clean["route_from"] and clean["route_to"]:
        if clean["route_from"] == clean["route_to"]:
            err("route_to", "Departure from and Arrival in cannot be the same airport")
        elif clean["route_to"] == station.code:
            movement = "ARR"
        elif clean["route_from"] == station.code:
            movement = "DEP"
        else:
            err("route_from", f"One of Departure from / Arrival in must be {station.code}")
    clean["movement"] = movement

    for field in ("departure_date", "arrival_date"):
        v = text(field)
        clean[field] = _parse_date(v) if v else None
        if v and clean[field] is None:
            err(field, "Use a date such as 2026-11-01")
    dep, arr = clean["departure_date"], clean["arrival_date"]
    if movement == "ARR" and arr is None and not any(e["field"] == "arrival_date" for e in errors):
        err("arrival_date", f"Arrival date at {station.code} is required")
    if movement == "DEP" and dep is None and not any(e["field"] == "departure_date" for e in errors):
        err("departure_date", f"Departure date from {station.code} is required")
    if dep and arr and not 0 <= (arr - dep).days <= MAX_DAYS_APART:
        err("arrival_date", f"Arrival must be on the departure date or up to {MAX_DAYS_APART} days after it")
    op_date = arr if movement == "ARR" else dep if movement == "DEP" else None
    clean["operating_date"] = op_date
    if op_date and op_date > local_today(station):
        err("arrival_date" if movement == "ARR" else "departure_date", f"{op_date} is in the future at {station.code}")

    reg = text("aircraft_reg").upper().replace(" ", "")
    if reg and "-" not in reg and reg.startswith("9N") and len(reg) == 5:
        reg = f"9N-{reg[2:]}"
    clean["aircraft_reg"] = reg
    clean["aircraft_type"] = text("aircraft_type").upper()
    if reg:
        if aircraft and reg not in aircraft:
            err("aircraft_reg", f"Choose one of {', '.join(aircraft)}")
        elif reg in aircraft:
            clean["aircraft_type"] = aircraft[reg]
    if len(clean["aircraft_reg"]) > 10:
        err("aircraft_reg", "At most 10 characters")
    if len(clean["aircraft_type"]) > 8:
        err("aircraft_type", "At most 8 characters")
    clean["remarks"] = text("remarks")
    if len(clean["remarks"]) > 300:
        err("remarks", "At most 300 characters")

    ftype = text("flight_type").upper() or "SCHEDULE"
    clean["flight_type"] = FLIGHT_TYPES.get(ftype, "SCHEDULE")
    if ftype not in FLIGHT_TYPES:
        err("flight_type", "Enter Schedule, Charter or VIP")
    clean["configuration"] = ""
    mtow = text("mtow_kg").replace(",", "").replace(" ", "")
    clean["mtow_kg"] = None
    if mtow:
        if mtow.endswith(".0"):
            mtow = mtow[:-2]
        if not mtow.isdigit() or not 0 < int(mtow) <= 700000:
            err("mtow_kg", "MTOW in kg, a whole number up to 700000")
        else:
            clean["mtow_kg"] = int(mtow)
    for flag in ("promo_period",):
        v = raw.get(flag)
        clean[flag] = v if isinstance(v, bool) else text(flag).upper() in YES
    one_leg = raw.get("one_leg_load")
    if isinstance(one_leg, bool):
        clean["one_leg_load"] = one_leg
    else:
        v = text("one_leg_load").upper()
        clean["one_leg_load"] = v in YES
        if v not in YES and v not in NO:
            err("one_leg_load", "Yes or No")
    atb = text("atb").upper().replace("_", " ").strip()
    atb = {"NO LOAD": "NO_LOAD"}.get(atb, atb)
    clean["atb"] = ATB_VALUES.get(atb, ATB_VALUES.get(atb.replace(" ", "_"), ""))
    if atb not in ATB_VALUES and atb.replace(" ", "_") not in ATB_VALUES:
        err("atb", "Leave blank, or enter No load (without load change) or Load (with load change)")

    tz = ZoneInfo(station.timezone)
    day = op_date or local_today(station)
    sched_text, actual_text = text("scheduled_local"), text("actual_local")
    sched = _parse_time(sched_text) if sched_text else None
    if sched_text and sched is None:
        err("scheduled_local", "Use 24-hour HH:MM in station local time")
    elif not sched_text and station.record_times:
        err("scheduled_local", "Scheduled time is required")
    clean["scheduled_at"] = _to_utc(day, sched, tz) if sched else None
    clean["actual_at"] = None
    if actual_text:
        actual = _parse_time(actual_text)
        if actual is None:
            err("actual_local", "Use 24-hour HH:MM in station local time")
        elif sched:
            # The actual time belongs to the day that puts it nearest the scheduled time.
            candidates = [_to_utc(day + timedelta(days=d), actual, tz) for d in (-1, 0, 1)]
            clean["actual_at"] = min(candidates, key=lambda c: abs(c - clean["scheduled_at"]))
        else:
            clean["actual_at"] = _to_utc(day, actual, tz)

    for field in ("pax_adult", "pax_child", "pax_infant"):
        v = text(field) or "0"
        if not v.isdigit() or int(v) > 999:
            err(field, "Whole number from 0 to 999")
            clean[field] = 0
        else:
            clean[field] = int(v)

    # POB: Nepali, foreigner and transit (DT) passengers; with the infants they make the total POB.
    for field in ("pax_nepali", "pax_foreign", "pax_transit", "pax_pob", "pax_saarc"):
        v = text(field)
        clean[field] = None
        if v:
            if not v.isdigit() or int(v) > 999:
                err(field, "Whole number from 0 to 999")
            else:
                clean[field] = int(v)
    # Transit passengers by onward sector ({"DXB": "12", ...}); when any is given, Transit (DT) is their total.
    sectors_raw = raw.get("transit_sectors") if isinstance(raw.get("transit_sectors"), dict) else {}
    sectors: dict[str, int] = {}
    for k, v in sectors_raw.items():
        key, val = str(k).strip().upper(), str(v if v is not None else "").strip()
        if not val:
            continue
        if not re.fullmatch(r"[A-Z]{3}", key):
            err("transit_sectors", f"{key or 'A sector'}: use the 3-letter airport code")
        elif not val.isdigit() or int(val) > 999:
            err("transit_sectors", f"Transit to {key}: whole number from 0 to 999")
        else:
            sectors[key] = int(val)
    clean["transit_sectors"] = dict(sorted(sectors.items()))
    if sectors:
        clean["pax_transit"] = sum(sectors.values())
        if clean.get("pax_pob") is not None and clean["pax_transit"] > clean["pax_pob"]:
            err("transit_sectors", f"Transit passengers ({clean['pax_transit']}) are more than the total POB ({clean['pax_pob']})")
    # Kathmandu / Phnom Penh: Total POB is Nepali + Foreigner + Transit (DT) + Infant when it is left blank.
    if station.code in ("KTM", "PHH") and clean.get("pax_pob") is None \
            and any(clean.get(f) is not None for f in ("pax_nepali", "pax_foreign", "pax_transit")):
        total = sum(clean.get(f) or 0 for f in ("pax_nepali", "pax_foreign", "pax_transit", "pax_infant"))
        if total <= 999:
            clean["pax_pob"] = total
    # Dhaka: infants are not head-counted, so Total POB is without them and only outside SAARC must fit in it.
    if station.code in ("DAC",) and clean.get("pax_pob") is not None and (clean.get("pax_transit") or 0) > clean["pax_pob"]:
        err("pax_transit", f"Outside SAARC ({clean.get('pax_transit') or 0}) is more than the total POB ({clean['pax_pob']})")
    # SAARC passengers are typed only at Dhaka; elsewhere, and on arrivals, nothing is kept. A typed figure that
    # differs from Total POB - outside SAARC (infants are not in the head count) is saved and listed by the transit check.
    if station.code not in transit_check.SPLIT_STATIONS or clean.get("movement", raw.get("movement")) == "ARR":
        clean["pax_saarc"] = None
    elif clean.get("pax_saarc") is not None and clean.get("pax_pob") is not None and clean["pax_saarc"] > clean["pax_pob"]:
        err("pax_saarc", f"SAARC passengers ({clean['pax_saarc']}) are more than the total POB ({clean['pax_pob']})")
    clean["cargo_in_kg"] = _kg(raw, "cargo_in_kg", err)
    clean["cargo_out_kg"] = _kg(raw, "cargo_out_kg", err)

    # services: {code: quantity}; not_used: [codes not provided]; service_notes: {code: text};
    # amounts: {code: amount typed instead of the worked-out one}
    services: dict[str, dict[str, Any]] = {}
    raw_services = raw.get("services") if isinstance(raw.get("services"), dict) else {}
    not_used = {str(c) for c in raw.get("not_used") or []} if isinstance(raw.get("not_used") or [], list) else set()
    notes = raw.get("service_notes") if isinstance(raw.get("service_notes"), dict) else {}
    amounts = raw.get("amounts") if isinstance(raw.get("amounts"), dict) else {}
    vendors = vendors_on(op_date) if op_date else {}
    for code in list(dict.fromkeys([*raw_services, *not_used])):
        value = raw_services.get(code)
        v = "" if value is None else str(value).strip()
        unused = code in not_used
        if v in ("", "0") and not unused:
            continue
        field = f"services.{code}"
        st = service_types.get(code)
        if st is None:
            err(field, f"Unknown service {code}")
            continue
        qty = Decimal("0")
        if v not in ("", "0"):
            try:
                qty = Decimal(v.replace(",", ""))
            except InvalidOperation:
                err(field, "Enter a number")
                continue
            if not qty.is_finite() or qty <= 0 or qty > 9999999 or qty != qty.quantize(Decimal("0.001")):
                err(field, "Quantity must be above 0, up to 3 decimals")
                continue
        if op_date is None:
            continue  # reported above (dates or routes)
        candidates = vendors.get(code, set())
        if len(candidates) != 1:
            err(field, f"{st.name} is {'not in any contract' if not candidates else 'in more than one contract'} at {station.code} on {op_date}; ask the contract team to check the contracts")
            continue
        if st.aircraft_types and not unused:
            allowed = [t.strip() for t in st.aircraft_types.split(",")]
            if clean["aircraft_type"] not in allowed:
                this = clean["aircraft_type"] or "without a registration"
                err(field, f"{st.name} is for {'/'.join(allowed)} aircraft only and this flight is {this}: "
                           "it is not charged here; remove it or use the line for this aircraft")
                continue
        note = str(notes.get(code) or "").strip()
        if len(note) > 200:
            err(field, "Note is at most 200 characters")
            continue
        if unused and not note:
            err(field, f"Say why {st.name} is recorded as not used")
            continue
        override = None
        typed = str(amounts.get(code) if amounts.get(code) is not None else "").strip().replace(",", "")
        if typed and not unused:
            try:
                override = Decimal(typed)
                if not override.is_finite() or override < 0 or override > Decimal("99999999.99") or override != override.quantize(Decimal("0.01")):
                    raise InvalidOperation
            except InvalidOperation:
                err(field, "Amount must be 0 or more, at most 2 decimals")
                continue
        services[code] = {"quantity": qty, "vendor_id": next(iter(candidates)), "not_used": unused, "note": note,
                          "amount_override": override}
    clean["services"] = services
    return clean, errors


def _num(v: Any) -> Any:
    if isinstance(v, Decimal):
        return f"{v.normalize():f}"
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


TRACKED = ("flight_number", "movement", "operating_date", "departure_date", "arrival_date", "route_from", "route_to",
           "aircraft_reg", "aircraft_type", "scheduled_at", "actual_at", "pax_adult", "pax_child", "pax_infant",
           "pax_nepali", "pax_foreign", "pax_transit", "pax_pob", "pax_saarc", "transit_sectors", "cargo_in_kg", "cargo_out_kg", "flight_type", "mtow_kg", "one_leg_load",
           "promo_period", "atb",
           "remarks")


def _snapshot(fields: dict[str, Any], services: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out = {f: _num(fields.get(f)) for f in TRACKED}
    for code, s in services.items():
        out[f"service {code}"] = {"quantity": _num(s["quantity"]), "not_used": s["not_used"], "note": s["note"],
                                  "amount": _num(s.get("amount_override"))}
    return out


def _snapshot_log(log: FlightLog) -> dict[str, Any]:
    return _snapshot({f: getattr(log, f) for f in TRACKED}, {
        s.service_code: {"quantity": s.quantity, "not_used": s.not_used, "note": s.note, "amount_override": s.amount_override}
        for s in log.services})


def changes_between(before: dict[str, Any], after: dict[str, Any]) -> dict[str, list[Any]]:
    return {k: [before.get(k), after.get(k)] for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)}


def serialize(log: FlightLog) -> dict[str, Any]:
    tz = ZoneInfo(log.station.timezone)

    def local(dt: datetime | None) -> str:
        return dt.astimezone(tz).strftime("%H:%M") if dt else ""

    def utc(dt: datetime | None) -> str | None:
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ") if dt else None

    def kg(v: Decimal | None) -> str:
        return "" if v is None else f"{v.normalize():f}"

    offset = 0
    if log.actual_at:
        offset = (log.actual_at.astimezone(tz).date() - log.operating_date).days
    return {
        "id": str(log.id), "version": log.version, "status": log.status, "return_reason": log.return_reason,
        "station_id": str(log.station_id), "station_code": log.station.code,
        "operating_date": log.operating_date.isoformat(),
        "departure_date": log.departure_date.isoformat() if log.departure_date else "",
        "arrival_date": log.arrival_date.isoformat() if log.arrival_date else "",
        "flight_number": log.flight_number, "movement": log.movement, "aircraft_reg": log.aircraft_reg,
        "aircraft_type": log.aircraft_type, "scheduled_local": local(log.scheduled_at),
        "actual_local": local(log.actual_at), "scheduled_utc": utc(log.scheduled_at), "actual_utc": utc(log.actual_at),
        "actual_day_offset": offset,
        "pax_adult": log.pax_adult, "pax_child": log.pax_child, "pax_infant": log.pax_infant, "remarks": log.remarks,
        "flight_type": log.flight_type, "mtow_kg": "" if log.mtow_kg is None else str(log.mtow_kg),
        "route_from": log.route_from, "route_to": log.route_to,
        "pax_nepali": "" if log.pax_nepali is None else str(log.pax_nepali),
        "pax_foreign": "" if log.pax_foreign is None else str(log.pax_foreign),
        "cargo_in_kg": kg(log.cargo_in_kg), "cargo_out_kg": kg(log.cargo_out_kg),
        "one_leg_load": log.one_leg_load, "promo_period": log.promo_period, "atb": log.atb,
        "pax_transit": "" if log.pax_transit is None else str(log.pax_transit),
        "pax_pob": "" if log.pax_pob is None else str(log.pax_pob),
        "pax_saarc": "" if log.pax_saarc is None else str(log.pax_saarc),
        "transit_sectors": {k: str(v) for k, v in (log.transit_sectors or {}).items()},
        "services": {s.service_code: f"{s.quantity.normalize():f}" for s in log.services if not s.not_used or s.quantity > 0},
        "not_used": [s.service_code for s in log.services if s.not_used],
        "service_notes": {s.service_code: s.note for s in log.services if s.note},
        "amounts": {s.service_code: f"{s.amount_override:.2f}" for s in log.services if s.amount_override is not None},
        "submitted_at": log.submitted_at.isoformat() if log.submitted_at else None,
        "verified_at": log.verified_at.isoformat() if log.verified_at else None,
        "verified_by_name": log.verified_by_name,
    }


def save_rows(db: Session, user: User, station: Station, rows: list[dict[str, Any]], by_natural_key: bool,
              default_reason: str = "") -> tuple[list[FlightLog], list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate every row, then write all or nothing. Returns (saved, row_errors, edits).
    A saved record can be changed again, with a reason; a verified record that changes goes back to
    not verified, so it has to be verified again. Every edit is kept in the audit history."""
    service_codes = {s.code: s for s in db.execute(select(ServiceType)).scalars()}
    vendor_cache: dict[date, dict[str, set[uuid.UUID]]] = {}

    def vendors_on(day: date) -> dict[str, set[uuid.UUID]]:
        if day not in vendor_cache:
            vendor_cache[day] = vendor_map(db, station.id, day)
        return vendor_cache[day]

    aircraft = aircraft_map(db)
    validated = [validate_row(raw, station, service_codes, vendors_on, aircraft) for raw in rows]
    ids = [uuid.UUID(str(raw["id"])) for raw in rows if raw.get("id")]
    dates = {clean["operating_date"] for clean, _ in validated if clean["operating_date"]}
    existing = list(db.execute(
        select(FlightLog).where(FlightLog.station_id == station.id,
                                or_(FlightLog.id.in_(ids or [uuid.uuid4()]), FlightLog.operating_date.in_(dates or [date.min])))
        .with_for_update()).scalars())
    by_id = {str(l.id): l for l in existing}
    by_key = {(l.operating_date, l.flight_number, l.movement): l for l in existing}

    row_errors: list[dict[str, Any]] = []
    plan: list[tuple[FlightLog | None, dict[str, Any], str]] = []
    seen: set[tuple] = set()
    for index, (raw, (clean, errors)) in enumerate(zip(rows, validated)):
        key = (clean["operating_date"], clean["flight_number"], clean["movement"])
        label = f"{clean['flight_number']} {clean['movement']} on {clean['operating_date']}"
        target: FlightLog | None = None
        if raw.get("id"):
            target = by_id.get(str(raw["id"]))
            if target is None:
                errors.append({"field": "flight_number", "message": "This record no longer exists; reload the list"})
            elif raw.get("version") is not None and int(raw["version"]) != target.version:
                errors.append({"field": "flight_number", "message": "Changed by someone else since you loaded it; reload the list"})
        elif by_natural_key:
            target = by_key.get(key)
        if all(key):
            other = by_key.get(key)
            if other is not None and other is not target:
                errors.append({"field": "flight_number", "message": f"{label} is already logged"})
            if key in seen:
                errors.append({"field": "flight_number", "message": f"{label} appears more than once"})
            seen.add(key)
        reason = str(raw.get("edit_reason") or "").strip() or default_reason
        if len(reason) > 300:
            errors.append({"field": "edit_reason", "message": "Reason is at most 300 characters"})
        if target is not None and not errors and _snapshot_log(target) != _snapshot(clean, clean["services"]) and not reason:
            errors.append({"field": "edit_reason", "message": "This flight is already saved; give the reason for the change in the remarks for the edit"})
        row_errors.extend({"index": index, **e} for e in errors)
        plan.append((target, clean, reason))
    if row_errors:
        return [], row_errors, []

    saved: list[FlightLog] = []
    edits: list[dict[str, Any]] = []
    for target, clean, reason in plan:
        services = clean.pop("services")
        before = None
        if target is None:
            target = FlightLog(station_id=station.id, created_by=user.id, status="DRAFT")
            target.station = station
            db.add(target)
            edits.append({"log": target, "created": True})
        else:
            before = _snapshot_log(target)
            if before == _snapshot(clean, services):
                saved.append(target)
                continue
            target.version += 1
        for field, value in clean.items():
            setattr(target, field, value)
        current = {s.service_code: s for s in target.services}
        for code, svc in current.items():
            if code not in services:
                target.services.remove(svc)
        for code, values in services.items():
            if code in current:
                for k, v in values.items():
                    setattr(current[code], k, v)
            else:
                target.services.append(FlightService(service_code=code, **values))
        if before is not None:
            was = target.status
            if was in ("VERIFIED", "SUBMITTED", "RETURNED"):
                # Corrected: back to not verified (the return reason stays in the audit history).
                target.status, target.verified_by, target.verified_at, target.verified_by_name = "DRAFT", None, None, ""
                target.submitted_at = target.submitted_by = None
                target.return_reason = None
            edits.append({"log": target, "reason": reason, "was_status": was,
                          "changes": changes_between(before, _snapshot_log(target))})
        saved.append(target)
    db.flush()
    return saved, [], edits


def build_template(codes: list[str], station_code: str) -> bytes:
    """One column per service code the station is contracted for."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Flight log"
    ws.append([label for _, label in BASE_COLUMNS] + codes)
    ws.append(["H9671", "2026-11-01", "2026-11-01", "DOH", station_code, "9N-ALM", "A320", "", "", 142, 9, 3, 120, 34,
               1250, 800, "Schedule", None, "No", "", ""] + [None] * len(codes))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_workbook(data: bytes, service_codes: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Read the first sheet into raw grid rows. Returns (rows, file-level problems)."""
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    header = next(it, None)
    if not header:
        return [], ["The first sheet is empty"]
    labels = {label.lower(): field for field, label in BASE_COLUMNS}
    labels.update({field: field for field, _ in BASE_COLUMNS})
    labels.update(OLD_LABELS)
    columns: dict[int, str] = {}
    unknown: list[str] = []
    for i, cell in enumerate(header):
        name = str(cell or "").strip()
        if not name:
            continue
        if name.lower() in labels:
            columns[i] = labels[name.lower()]
        elif name.upper() in service_codes:
            columns[i] = "services." + name.upper()
        else:
            unknown.append(name)
    problems = [f"Unrecognised column '{u}' was ignored" for u in unknown]
    found = set(columns.values())
    missing = [label for field, label in BASE_COLUMNS if field in REQUIRED_COLUMNS and field not in found]
    if not {"departure_date", "arrival_date"} & found:
        missing.append("Departure date or Arrival date")
    if missing:
        return [], [f"Missing required column(s): {', '.join(missing)}. Download the template for the expected layout."]

    rows: list[dict[str, Any]] = []
    for excel_row, values in enumerate(it, start=2):
        if values is None or all(v is None or str(v).strip() == "" for v in values):
            continue
        if len(rows) >= MAX_IMPORT_ROWS:
            problems.append(f"Only the first {MAX_IMPORT_ROWS} rows were read")
            break
        row: dict[str, Any] = {"excel_row": excel_row, "services": {}}
        for i, field in columns.items():
            v = values[i] if i < len(values) else None
            if isinstance(v, datetime) and field.endswith("_date"):
                v = v.date().isoformat()
            elif isinstance(v, date) and not isinstance(v, datetime):
                v = v.isoformat()
            elif isinstance(v, (datetime, time)):
                v = v.strftime("%H:%M")
            elif isinstance(v, float) and v.is_integer():
                v = int(v)
            s = "" if v is None else str(v).strip()
            if field.startswith("services."):
                row["services"][field[9:]] = s
            else:
                row[field] = s
        rows.append(row)
    if not rows:
        problems.append("No data rows found below the header")
    return rows, problems
