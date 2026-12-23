"""Administration: reference data, rates, users and permissions, audit history, background jobs."""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import available_timezones

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.exc import IntegrityError

from ..deps import CurrentUser, Db, audit, require, scoped
from ..models import (
    Aircraft,
    ApprovalPermission, AuditLog, Contract, JobRun, RateVersion, ServiceType, Station, Tolerance,
    User, Vendor,
)
from ..security import hash_password, password_problem, temporary_password_problem
from ..worker import HANDLERS, dispatch

router = APIRouter(tags=["admin"])
ADMIN = require("admin")
RATES = require("rates.manage")   # contract team (and administrators)


def _page(db, query, page: int, page_size: int):
    total = db.execute(select(func.count()).select_from(query.order_by(None).subquery())).scalar_one()
    rows = db.execute(query.offset((page - 1) * page_size).limit(page_size)).unique().scalars().all()
    return rows, total


# ---- reference lists available to every signed-in user (station scoped) ----

@router.get("/stations")
def stations(db: Db, user: CurrentUser):
    rows = db.execute(scoped(select(Station), Station.id, user).order_by(Station.code)).scalars()
    return [{"id": str(s.id), "code": s.code, "name": s.name, "timezone": s.timezone, "active": s.active} for s in rows]


@router.get("/vendors")
def vendors(db: Db, user: CurrentUser, station_id: uuid.UUID | None = None):
    query = select(Vendor).order_by(Vendor.name)
    if station_id:
        query = query.where(Vendor.id.in_(select(Contract.vendor_id).where(Contract.station_id == station_id, Contract.active.is_(True))))
    return [{"id": str(v.id), "code": v.code, "name": v.name, "active": v.active} for v in db.execute(query).scalars()]


@router.get("/service-types")
def service_types(db: Db, user: CurrentUser):
    return [_service(s) for s in db.execute(select(ServiceType).order_by(ServiceType.sort_order, ServiceType.code)).scalars()]


def _service(s: ServiceType) -> dict:
    return {"id": s.code, "code": s.code, "name": s.name, "unit": s.unit, "sgha_section": s.sgha_section,
            "category": s.category, "common": s.common, "aircraft_types": s.aircraft_types, "sort_order": s.sort_order}


# ---- service catalogue ----

class ServiceIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9_]{2,24}$")
    name: str = Field(min_length=2, max_length=120)
    unit: str = Field(min_length=2, max_length=60)
    sgha_section: str = Field(default="", max_length=30)
    category: str = Field(default="General", min_length=2, max_length=40)
    common: bool = False
    aircraft_types: str | None = Field(default=None, max_length=60)
    sort_order: int = Field(default=500, ge=0, le=100000)


@router.get("/admin/service-types")
def admin_services(db: Db, q: str = "", user: User = RATES):
    query = select(ServiceType).order_by(ServiceType.sort_order, ServiceType.code)
    if q:
        query = query.where(or_(ServiceType.code.ilike(f"%{q}%"), ServiceType.name.ilike(f"%{q}%"),
                                ServiceType.sgha_section.ilike(f"%{q}%"), ServiceType.category.ilike(f"%{q}%")))
    return [_service(s) for s in db.execute(query).scalars()]


@router.post("/admin/service-types", status_code=201)
def create_service(body: ServiceIn, db: Db, user: User = RATES):
    if db.get(ServiceType, body.code):
        raise HTTPException(409, f"Service code {body.code} already exists")
    values = body.model_dump()
    values["aircraft_types"] = ",".join(t.strip().upper() for t in (body.aircraft_types or "").split(",") if t.strip()) or None
    db.add(ServiceType(**values))
    audit(db, user, "service.created", "service_type", body.code, **values)
    return {"id": body.code}


class ServicePatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    unit: str | None = Field(default=None, min_length=2, max_length=60)
    sgha_section: str | None = Field(default=None, max_length=30)
    category: str | None = Field(default=None, min_length=2, max_length=40)
    common: bool | None = None


@router.patch("/admin/service-types/{code}")
def update_service(code: str, body: ServicePatch, db: Db, user: User = RATES):
    service = db.get(ServiceType, code)
    if service is None:
        raise HTTPException(404, "Not found")
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(service, k, v)
    audit(db, user, "service.updated", "service_type", code, **changes)
    return {"id": code}


@router.get("/contract-currencies")
def contract_currencies(vendor_id: uuid.UUID, station_id: uuid.UUID, db: Db, user: CurrentUser):
    return sorted(set(db.execute(select(Contract.currency).where(
        Contract.vendor_id == vendor_id, Contract.station_id == station_id, Contract.active.is_(True))).scalars()))


# ---- stations ----

class StationIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z]{3,4}$")
    name: str = Field(min_length=2, max_length=120)
    timezone: str
    active: bool = True
    record_times: bool = True   # scheduled and actual times are logged for each flight


def _check_tz(tz: str) -> None:
    if tz not in available_timezones():
        raise HTTPException(422, "Unknown time zone. Use an IANA name such as Asia/Kathmandu.")


@router.get("/admin/stations")
def admin_stations(db: Db, q: str = "", user: User = ADMIN):
    query = select(Station).order_by(Station.code)
    if q:
        query = query.where(or_(Station.code.ilike(f"%{q}%"), Station.name.ilike(f"%{q}%")))
    return [{"id": str(s.id), "code": s.code, "name": s.name, "timezone": s.timezone, "active": s.active,
             "record_times": s.record_times, "is_demo": s.is_demo} for s in db.execute(query).scalars()]


@router.post("/admin/stations", status_code=201)
def create_station(body: StationIn, db: Db, user: User = ADMIN):
    _check_tz(body.timezone)
    station = Station(**body.model_dump())
    db.add(station)
    db.flush()
    audit(db, user, "station.created", "station", station.id, station.id, **body.model_dump())
    return {"id": str(station.id)}


class StationPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    timezone: str | None = None
    active: bool | None = None
    record_times: bool | None = None


@router.patch("/admin/stations/{station_id}")
def update_station(station_id: uuid.UUID, body: StationPatch, db: Db, user: User = ADMIN):
    station = db.get(Station, station_id)
    if station is None:
        raise HTTPException(404, "Not found")
    changes = body.model_dump(exclude_none=True)
    if "timezone" in changes:
        _check_tz(changes["timezone"])
    for k, v in changes.items():
        setattr(station, k, v)
    audit(db, user, "station.updated", "station", station.id, station.id, **changes)
    return {"id": str(station.id)}


# ---- aircraft (registrations offered in the flight log) ----

class AircraftIn(BaseModel):
    registration: str = Field(pattern=r"^[A-Z0-9]{1,2}-?[A-Z0-9]{2,6}$")
    aircraft_type: str = Field(pattern=r"^[A-Z0-9]{2,8}$")
    active: bool = True
    mtow_kg: int | None = Field(default=None, gt=0, le=700000)


class AircraftPatch(BaseModel):
    aircraft_type: str | None = Field(default=None, pattern=r"^[A-Z0-9]{2,8}$")
    active: bool | None = None
    mtow_kg: int | None = Field(default=None, gt=0, le=700000)


@router.get("/admin/aircraft")
def list_aircraft(db: Db, user: User = ADMIN):
    return [{"id": a.registration, "registration": a.registration, "aircraft_type": a.aircraft_type, "active": a.active,
             "mtow_kg": a.mtow_kg}
            for a in db.execute(select(Aircraft).order_by(Aircraft.registration)).scalars()]


@router.post("/admin/aircraft", status_code=201)
def create_aircraft(body: AircraftIn, db: Db, user: User = ADMIN):
    if db.get(Aircraft, body.registration) is not None:
        raise HTTPException(409, f"{body.registration} is already in the list")
    db.add(Aircraft(**body.model_dump()))
    audit(db, user, "aircraft.created", "aircraft", body.registration, **body.model_dump())
    return {"registration": body.registration}


@router.patch("/admin/aircraft/{registration}")
def update_aircraft(registration: str, body: AircraftPatch, db: Db, user: User = ADMIN):
    a = db.get(Aircraft, registration)
    if a is None:
        raise HTTPException(404, "Not found")
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(a, k, v)
    audit(db, user, "aircraft.updated", "aircraft", registration, **changes)
    return {"registration": registration}


# ---- vendors ----

class VendorIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9]{2,12}$")
    name: str = Field(min_length=2, max_length=160)
    active: bool = True


@router.get("/admin/vendors")
def admin_vendors(db: Db, q: str = "", user: User = RATES):
    query = select(Vendor).order_by(Vendor.name)
    if q:
        query = query.where(or_(Vendor.code.ilike(f"%{q}%"), Vendor.name.ilike(f"%{q}%")))
    return [{"id": str(v.id), "code": v.code, "name": v.name, "active": v.active} for v in db.execute(query).scalars()]


@router.post("/admin/vendors", status_code=201)
def create_vendor(body: VendorIn, db: Db, user: User = RATES):
    vendor = Vendor(**body.model_dump())
    db.add(vendor)
    db.flush()
    audit(db, user, "vendor.created", "vendor", vendor.id, **body.model_dump())
    return {"id": str(vendor.id)}


class VendorPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    active: bool | None = None


@router.patch("/admin/vendors/{vendor_id}")
def update_vendor(vendor_id: uuid.UUID, body: VendorPatch, db: Db, user: User = RATES):
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise HTTPException(404, "Not found")
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(vendor, k, v)
    audit(db, user, "vendor.updated", "vendor", vendor.id, **changes)
    return {"id": str(vendor.id)}


# ---- contracts ----

class ContractIn(BaseModel):
    vendor_id: uuid.UUID
    station_id: uuid.UUID
    reference: str = Field(min_length=3, max_length=40)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    valid_from: date
    valid_to: date | None = None
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    escalation_min_pct: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    notes: str = Field(default="", max_length=600)
    tax_name: str = Field(default="VAT", min_length=1, max_length=20)
    tax_pct: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)


def _contract(c: Contract) -> dict:
    return {"id": str(c.id), "reference": c.reference, "vendor_id": str(c.vendor_id), "vendor": c.vendor.name,
            "station_id": str(c.station_id), "station": c.station.code, "currency": c.currency,
            "valid_from": c.valid_from.isoformat(), "valid_to": c.valid_to.isoformat() if c.valid_to else None,
            "active": c.active, "payment_terms_days": c.payment_terms_days,
            "escalation_min_pct": str(c.escalation_min_pct) if c.escalation_min_pct is not None else None, "notes": c.notes,
            "tax_name": c.tax_name, "tax_pct": f"{c.tax_pct.normalize():f}" if c.tax_pct is not None else None,
            "invoice_kind": c.invoice_kind,
            "guarantee_until": c.guarantee_until.isoformat() if c.guarantee_until else None, "guarantee_note": c.guarantee_note}


@router.get("/admin/contracts")
def admin_contracts(db: Db, q: str = "", user: User = RATES):
    query = select(Contract).join(Vendor).join(Station).order_by(Station.code, Vendor.name)
    if q:
        query = query.where(or_(Contract.reference.ilike(f"%{q}%"), Vendor.name.ilike(f"%{q}%"),
                                Station.code.ilike(f"%{q}%"), Contract.currency.ilike(f"%{q}%")))
    return [_contract(c) for c in db.execute(query).unique().scalars()]


@router.post("/admin/contracts", status_code=201)
def create_contract(body: ContractIn, db: Db, user: User = RATES):
    if body.valid_to and body.valid_to < body.valid_from:
        raise HTTPException(422, "Valid-to date is before valid-from")
    contract = Contract(**body.model_dump())
    db.add(contract)
    db.flush()
    audit(db, user, "contract.created", "contract", contract.id, contract.station_id, **body.model_dump())
    return {"id": str(contract.id)}


class ContractPatch(BaseModel):
    valid_to: date | None = None
    tax_name: str | None = Field(default=None, min_length=1, max_length=20)
    tax_pct: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    active: bool | None = None
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    escalation_min_pct: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    notes: str | None = Field(default=None, max_length=600)
    invoice_kind: str | None = Field(default=None, pattern="^(|AIRPORT|GROUND_HANDLING)$")
    guarantee_until: date | None = None
    guarantee_note: str | None = Field(default=None, max_length=200)


@router.patch("/admin/contracts/{contract_id}")
def update_contract(contract_id: uuid.UUID, body: ContractPatch, db: Db, user: User = RATES):
    contract = db.get(Contract, contract_id)
    if contract is None:
        raise HTTPException(404, "Not found")
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        if k in ("active", "notes", "tax_name", "invoice_kind", "guarantee_note") and v is None:
            continue
        setattr(contract, k, v)
    audit(db, user, "contract.updated", "contract", contract.id, contract.station_id, **changes)
    return {"id": str(contract.id)}


# ---- rate versions ----

class RateIn(BaseModel):
    contract_id: uuid.UUID
    service_code: str
    unit_rate: Decimal = Field(ge=0, le=Decimal("9999999"), decimal_places=4)
    effective_from: date
    effective_to: date | None = None
    source_note: str = Field(default="", max_length=200)
    min_quantity: Decimal | None = Field(default=None, gt=0, decimal_places=3)
    round_up: bool = False
    on_quotation: bool = False
    basis: str = Field(default="UNIT", pattern="^(UNIT|PERCENT)$")
    percent: Decimal | None = Field(default=None, ge=-100, le=1000, decimal_places=3)
    percent_of: list[str] = Field(default_factory=list, max_length=20)
    mtow_from_kg: int | None = Field(default=None, ge=0, le=700000)
    mtow_to_kg: int | None = Field(default=None, gt=0, le=700000)
    quantity_from: str | None = Field(default=None, pattern="^(|POB_NEPALI|POB_FOREIGN|POB_TOTAL|CARGO_KG|MTOW_T)$")
    quantity_from: str = Field(default="", pattern="^(|POB_NEPALI|POB_FOREIGN|POB_TOTAL|CARGO_KG|MTOW_T)$")


def _rate(r: RateVersion, names: dict) -> dict:
    return {"id": str(r.id), "contract_id": str(r.contract_id), "contract": r.contract.reference,
            "vendor": r.contract.vendor.name, "station": r.contract.station.code, "currency": r.contract.currency,
            "service_code": r.service_code, "unit_rate": f"{r.unit_rate.normalize():f}",
            "effective_from": r.effective_from.isoformat(),
            "effective_to": r.effective_to.isoformat() if r.effective_to else None, "status": r.status,
            "min_quantity": f"{r.min_quantity.normalize():f}" if r.min_quantity is not None else None,
            "round_up": r.round_up, "on_quotation": r.on_quotation, "basis": r.basis,
            "percent": f"{r.percent.normalize():f}" if r.percent is not None else None,
            "percent_of": [c for c in r.percent_of.split(",") if c], "mtow_from_kg": r.mtow_from_kg, "mtow_to_kg": r.mtow_to_kg, "quantity_from": r.quantity_from, "service_name": names.get("svc:" + r.service_code, r.service_code),
            "sgha_section": names.get("sec:" + r.service_code, ""),
            "source_note": r.source_note, "created_by": names.get(r.created_by), "approved_by": names.get(r.approved_by),
            "approved_at": r.approved_at.isoformat() if r.approved_at else None}


@router.get("/admin/rate-versions")
def admin_rates(db: Db, q: str = "", status: str = "", user: User = RATES):
    query = (select(RateVersion).join(Contract, RateVersion.contract_id == Contract.id).join(Vendor).join(Station)
             .order_by(Station.code, Vendor.name, RateVersion.service_code, RateVersion.effective_from.desc()))
    if q:
        query = query.where(or_(Contract.reference.ilike(f"%{q}%"), Vendor.name.ilike(f"%{q}%"),
                                Station.code.ilike(f"%{q}%"), RateVersion.service_code.ilike(f"%{q}%"),
                                RateVersion.source_note.ilike(f"%{q}%")))
    if status:
        query = query.where(RateVersion.status == status)
    names: dict = dict(db.execute(select(User.id, User.full_name)).all())
    for st in db.execute(select(ServiceType)).scalars():
        names["svc:" + st.code], names["sec:" + st.code] = st.name, st.sgha_section
    return [_rate(r, names) for r in db.execute(query.limit(2000)).unique().scalars()]


@router.post("/admin/rate-versions", status_code=201)
def create_rate(body: RateIn, db: Db, user: User = RATES):
    contract = db.get(Contract, body.contract_id)
    if contract is None or db.get(ServiceType, body.service_code) is None:
        raise HTTPException(422, "Unknown contract or service")
    if body.effective_to and body.effective_to < body.effective_from:
        raise HTTPException(422, "Effective-to date is before effective-from")
    data = _check_rate_rules(db, body.model_dump())
    rate = RateVersion(**data, status="DRAFT", created_by=user.id)
    db.add(rate)
    db.flush()
    audit(db, user, "rate.created", "rate_version", rate.id, contract.station_id, contract=contract.reference,
          service=body.service_code, unit_rate=body.unit_rate, effective_from=body.effective_from)
    return {"id": str(rate.id)}


def _check_rate_rules(db, data: dict) -> dict:
    """Shared checks for a new or corrected rate. Returns the values ready for the model."""
    if data.get("on_quotation") and data.get("unit_rate"):
        raise HTTPException(422, "A rate on quotation has no fixed unit rate; enter 0")
    if data.get("basis") == "PERCENT":
        if data.get("percent") is None:
            raise HTTPException(422, "Enter the percentage")
        if data.get("mtow_from_kg") is not None or data.get("mtow_to_kg") is not None:
            raise HTTPException(422, "A percentage rate has no MTOW band")
        data["unit_rate"], data["on_quotation"], data["min_quantity"], data["round_up"] = Decimal(0), False, None, False
        data["quantity_from"] = ""
    else:
        data["percent"] = None
        data["percent_of"] = []
    codes = data.get("percent_of") or []
    if isinstance(codes, list):
        unknown = [c for c in codes if db.get(ServiceType, c) is None]
        if unknown:
            raise HTTPException(422, f"Unknown service(s): {', '.join(unknown)}")
        data["percent_of"] = ",".join(codes)
    lo, hi = data.get("mtow_from_kg"), data.get("mtow_to_kg")
    if lo is not None and hi is not None and hi < lo:
        raise HTTPException(422, "MTOW 'to' is below MTOW 'from'")
    return data


def _approve(db, user: User, rate: RateVersion) -> None:
    """Approve one draft. Raises HTTPException with the reason when it cannot be approved."""
    if rate.status != "DRAFT":
        raise HTTPException(409, "Only a draft rate can be approved")
    if rate.created_by == user.id:
        raise HTTPException(403, "A rate must be approved by a different person than the one who entered it")
    # An open-ended approved predecessor is closed the day before the new rate starts.
    previous = db.execute(select(RateVersion).where(
        RateVersion.contract_id == rate.contract_id, RateVersion.service_code == rate.service_code,
        RateVersion.status == "APPROVED", RateVersion.effective_to.is_(None),
        RateVersion.effective_from < rate.effective_from,
        RateVersion.mtow_from_kg.is_not_distinct_from(rate.mtow_from_kg),
        RateVersion.mtow_to_kg.is_not_distinct_from(rate.mtow_to_kg)).with_for_update()).scalar_one_or_none()
    try:
        with db.begin_nested():  # all or nothing for this one rate, so a bulk approval can carry on
            if previous is not None:
                previous.effective_to = rate.effective_from - timedelta(days=1)
                audit(db, user, "rate.closed", "rate_version", previous.id, rate.contract.station_id,
                      effective_to=previous.effective_to, superseded_by=rate.id)
                db.flush()
            rate.status, rate.approved_by, rate.approved_at = "APPROVED", user.id, datetime.now(timezone.utc)
            db.flush()
    except IntegrityError:
        raise HTTPException(409, f"{rate.service_code}: another approved rate for this contract and service overlaps "
                                 "these dates. Adjust the effective dates or retire the other rate first.") from None
    audit(db, user, "rate.approved", "rate_version", rate.id, rate.contract.station_id, unit_rate=rate.unit_rate,
          service=rate.service_code, effective_from=rate.effective_from)


@router.post("/admin/rate-versions/{rate_id}/approve")
def approve_rate(rate_id: uuid.UUID, db: Db, user: User = RATES):
    rate = db.execute(select(RateVersion).where(RateVersion.id == rate_id).with_for_update()).scalar_one_or_none()
    if rate is None:
        raise HTTPException(404, "Not found")
    _approve(db, user, rate)
    return {"id": str(rate.id)}


@router.post("/admin/contracts/{contract_id}/approve-drafts")
def approve_contract_drafts(contract_id: uuid.UUID, db: Db, user: User = RATES):
    """Approve every draft rate of a contract that another administrator entered (for a whole
    agreement or a yearly escalation). Drafts that cannot be approved are reported, not skipped silently."""
    if db.get(Contract, contract_id) is None:
        raise HTTPException(404, "Not found")
    drafts = db.execute(select(RateVersion).where(RateVersion.contract_id == contract_id, RateVersion.status == "DRAFT")
                        .order_by(RateVersion.effective_from).with_for_update()).scalars().all()
    approved, problems = 0, []
    for rate in drafts:
        try:
            _approve(db, user, rate)
            approved += 1
        except HTTPException as exc:
            problems.append(f"{rate.service_code} from {rate.effective_from}: {exc.detail}")
    return {"approved": approved, "not_approved": problems}


class EscalateIn(BaseModel):
    effective_from: date
    percent: Decimal = Field(ge=0, le=100, decimal_places=3)
    source_note: str = Field(min_length=5, max_length=160)


@router.post("/admin/contracts/{contract_id}/escalate", status_code=201)
def escalate_contract(contract_id: uuid.UUID, body: EscalateIn, db: Db, user: User = RATES):
    """Create DRAFT rate versions from the given date: every fixed rate in force the day before,
    increased by the percentage and rounded to 2 decimals. Nothing applies until a second
    administrator approves the drafts against the vendor's published rates."""
    contract = db.get(Contract, contract_id)
    if contract is None:
        raise HTTPException(404, "Not found")
    if contract.escalation_min_pct is not None and body.percent < contract.escalation_min_pct:
        raise HTTPException(422, f"This contract's minimum yearly increase is {contract.escalation_min_pct}%")
    before = body.effective_from - timedelta(days=1)
    current = db.execute(select(RateVersion).where(
        RateVersion.contract_id == contract_id, RateVersion.status == "APPROVED", RateVersion.effective_from <= before,
        or_(RateVersion.effective_to.is_(None), RateVersion.effective_to >= before))).scalars().all()
    if not current:
        raise HTTPException(422, f"No approved rates are in force on {before} to escalate")
    existing = set(db.execute(select(RateVersion.service_code).where(
        RateVersion.contract_id == contract_id, RateVersion.status != "RETIRED",
        RateVersion.effective_from == body.effective_from)).scalars())
    factor = Decimal(1) + body.percent / Decimal(100)
    created = 0
    for rate in current:
        if rate.service_code in existing:
            continue
        new_rate = rate.unit_rate if rate.on_quotation or rate.basis == "PERCENT" else (rate.unit_rate * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        db.add(RateVersion(contract_id=contract_id, service_code=rate.service_code, unit_rate=new_rate,
                           effective_from=body.effective_from, min_quantity=rate.min_quantity, round_up=rate.round_up,
                           on_quotation=rate.on_quotation, basis=rate.basis, percent=rate.percent, percent_of=rate.percent_of,
                           mtow_from_kg=rate.mtow_from_kg, mtow_to_kg=rate.mtow_to_kg, quantity_from=rate.quantity_from,
                           status="DRAFT", created_by=user.id,
                           source_note=f"+{body.percent.normalize():f}% on {rate.unit_rate.normalize():f}. {body.source_note}"[:200]))
        created += 1
    audit(db, user, "contract.escalated", "contract", contract.id, contract.station_id, percent=body.percent,
          effective_from=body.effective_from, drafts=created, note=body.source_note)
    return {"drafts_created": created, "skipped_existing": len(current) - created}


class RatePatch(BaseModel):
    unit_rate: Decimal | None = Field(default=None, ge=0, le=Decimal("9999999"), decimal_places=4)
    effective_from: date | None = None
    effective_to: date | None = None
    min_quantity: Decimal | None = Field(default=None, gt=0, decimal_places=3)
    round_up: bool | None = None
    source_note: str | None = Field(default=None, max_length=200)
    on_quotation: bool | None = None
    basis: str | None = Field(default=None, pattern="^(UNIT|PERCENT)$")
    percent: Decimal | None = Field(default=None, ge=-100, le=1000, decimal_places=3)
    percent_of: list[str] | None = Field(default=None, max_length=20)
    mtow_from_kg: int | None = Field(default=None, ge=0, le=700000)
    mtow_to_kg: int | None = Field(default=None, gt=0, le=700000)


@router.patch("/admin/rate-versions/{rate_id}")
def correct_draft_rate(rate_id: uuid.UUID, body: RatePatch, db: Db, user: User = RATES):
    """Correct a draft (for example an amount checked against the signed agreement). The administrator
    who corrects it becomes the one who entered it, so someone else must still approve it."""
    rate = db.execute(select(RateVersion).where(RateVersion.id == rate_id).with_for_update()).scalar_one_or_none()
    if rate is None:
        raise HTTPException(404, "Not found")
    if rate.status != "DRAFT":
        raise HTTPException(409, "Only a draft can be corrected. Enter a new rate version instead.")
    changes = body.model_dump(exclude_unset=True)
    before = {k: getattr(rate, k) for k in changes}
    current = {k: getattr(rate, k) for k in ("unit_rate", "effective_from", "effective_to", "min_quantity", "round_up",
                                              "source_note", "on_quotation", "basis", "percent", "mtow_from_kg", "mtow_to_kg",
                                              "quantity_from")}
    current["percent_of"] = [c for c in rate.percent_of.split(",") if c]
    for k, v in changes.items():
        if v is None and k in ("unit_rate", "effective_from", "round_up", "source_note", "on_quotation", "basis", "percent_of",
                               "quantity_from"):
            continue
        current[k] = v
    data = _check_rate_rules(db, current)
    for k, v in data.items():
        setattr(rate, k, v)
    if rate.effective_to and rate.effective_to < rate.effective_from:
        raise HTTPException(422, "Effective-to date is before effective-from")
    rate.created_by = user.id
    audit(db, user, "rate.corrected", "rate_version", rate.id, rate.contract.station_id, service=rate.service_code,
          before=str(before), after=str(changes))
    return {"id": str(rate.id)}


@router.post("/admin/rate-versions/{rate_id}/retire")
def retire_rate(rate_id: uuid.UUID, db: Db, user: User = RATES):
    rate = db.get(RateVersion, rate_id)
    if rate is None:
        raise HTTPException(404, "Not found")
    if rate.status == "RETIRED":
        raise HTTPException(409, "Already retired")
    was = rate.status
    rate.status = "RETIRED"
    if rate.approved_by is None:  # a draft that was never approved: record who withdrew it
        rate.approved_by, rate.approved_at = user.id, datetime.now(timezone.utc)
    audit(db, user, "rate.retired", "rate_version", rate.id, rate.contract.station_id, previous_status=was)
    return {"id": str(rate.id)}


# ---- signed agreements that can be loaded in one step ----

def _agreements():
    from ..agreements import biman_dac, caab_dac_bdt, caab_dac_usd, daco_dmm, dnata_dxb, dxb_airport, klia_kul, matar_doh, nac_ktm, nac_sgha, pos_kul, qas_doh, rac_ruh, sgs_dmm, sgs_ruh
    return {"matar-doh": matar_doh, "qas-doh": qas_doh, "klia-kul": klia_kul, "pos-kul": pos_kul,
            "dxb-airport": dxb_airport, "dnata-dxb": dnata_dxb, "daco-dmm": daco_dmm, "sgs-dmm": sgs_dmm, "biman-dac": biman_dac, "caab-dac-bdt": caab_dac_bdt, "caab-dac-usd": caab_dac_usd, "rac-ruh": rac_ruh, "sgs-ruh": sgs_ruh,
            "ktm-station": nac_ktm, "nac-sgha": nac_sgha}


@router.get("/admin/agreements")
def agreements(db: Db, user: User = RATES):
    out = []
    for key, mod in _agreements().items():
        if hasattr(mod, "loaded_stations"):        # one list loadable at several stations
            stations = mod.loaded_stations(db)
        else:
            loaded = db.execute(select(Contract).where(Contract.reference == mod.CONTRACT_REF)).scalar_one_or_none()
            stations = [loaded.station.code] if loaded else []
        out.append({"multi_station": False, **mod.summary(), "key": key,
                    "loaded_at_station": ", ".join(stations) or None, "loaded_at_stations": stations})
    return out


class LoadAgreementIn(BaseModel):
    station_id: uuid.UUID


@router.post("/admin/agreements/{key}/load", status_code=201)
def load_agreement(key: str, body: LoadAgreementIn, db: Db, user: User = RATES):
    """Enter a transcribed agreement as DRAFT rates. Another administrator approves them after
    checking them against the signed copy."""
    mod = _agreements().get(key)
    station = db.get(Station, body.station_id)
    if mod is None or station is None:
        raise HTTPException(404, "Not found")
    try:
        contract, clear, unclear = mod.load(db, station, user)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    audit(db, user, "contract.loaded", "contract", contract.id, station.id, reference=contract.reference, agreement=key,
          drafts=len(clear) + len(unclear), unclear=[r.service_code for r in unclear])
    return {"contract_id": str(contract.id), "drafts": len(clear) + len(unclear), "unclear": len(unclear)}


# ---- demo data inside a real installation ----

@router.get("/admin/demo-data")
def demo_status(db: Db, user: User = ADMIN):
    from ..demo import status
    return status(db)


@router.post("/admin/demo-data/load", status_code=201)
def demo_load(db: Db, user: User = ADMIN):
    from ..demo import status
    from ..seed import load_demo
    st = status(db)
    if not st["can_load"]:
        raise HTTPException(409, "Demo data is already loaded." if st["loaded"] else st["load_blocked_reason"])
    load_demo(db)
    db.flush()
    after = status(db)
    audit(db, user, "demo.loaded", "system", "demo-data", **after["counts"])
    return after


class RemoveDemoIn(BaseModel):
    confirm: str


@router.post("/admin/demo-data/remove")
def demo_remove(body: RemoveDemoIn, db: Db, user: User = ADMIN):
    """Delete every demo record, leaving only real data. All or nothing."""
    from ..demo import DemoError, _pending_files, delete_files_after_commit, remove_demo
    if body.confirm.strip().upper() != "REMOVE DEMO DATA":
        raise HTTPException(422, "Type REMOVE DEMO DATA to confirm")
    if user.is_demo:
        raise HTTPException(403, "Sign in as a real administrator to remove demo data")
    try:
        removed = remove_demo(db)
    except DemoError as exc:
        raise HTTPException(409, str(exc)) from None
    except IntegrityError:
        db.rollback()
        _pending_files.clear()
        raise HTTPException(409, "Some real records refer to demo people or records (for example a real invoice "
                                 "handled by a demo person), so nothing was removed. Ask IT to look at the audit history.") from None
    audit(db, user, "demo.removed", "system", "demo-data", **removed)
    db.commit()
    removed["files"] = delete_files_after_commit()
    return {"removed": removed}


# ---- tolerances ----

class ToleranceIn(BaseModel):
    absolute: Decimal = Field(ge=0, le=Decimal("100000"), decimal_places=2)


@router.get("/admin/tolerances")
def tolerances(db: Db, user: User = ADMIN):
    return [{"currency": t.currency, "absolute": str(t.absolute)} for t in db.execute(select(Tolerance).order_by(Tolerance.currency)).scalars()]


@router.put("/admin/tolerances/{currency}")
def set_tolerance(currency: str, body: ToleranceIn, db: Db, user: User = ADMIN):
    if not (len(currency) == 3 and currency.isalpha() and currency.isupper()):
        raise HTTPException(422, "Currency must be a 3-letter code")
    tol = db.get(Tolerance, currency)
    if tol is None:
        db.add(Tolerance(currency=currency, absolute=body.absolute))
    else:
        tol.absolute = body.absolute
    audit(db, user, "tolerance.set", "tolerance", currency, absolute=body.absolute)
    return {"currency": currency}


# ---- users and approval permissions ----
# Roles that can be given to people now that the system covers flight records and service verification only.
ASSIGNABLE_ROLES = ("STATION_AGENT", "STATION_MANAGER", "CONTRACT_TEAM", "FLIGHT_DISPATCH", "ADMIN")

class PermissionIn(BaseModel):
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    approve_limit: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    can_handoff: bool = False


class UserIn(BaseModel):
    username: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._-]{3,60}$")
    email: str | None = Field(default=None, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    full_name: str = Field(min_length=2, max_length=120)
    role: str
    all_stations: bool = False
    station_ids: list[uuid.UUID] = []
    password: str = Field(max_length=200)
    must_change_password: bool = True  # the administrator hands out a temporary password


class UserPatch(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    role: str | None = None
    active: bool | None = None
    all_stations: bool | None = None
    station_ids: list[uuid.UUID] | None = None
    permissions: list[PermissionIn] | None = None
    username: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._-]{3,60}$")
    email: str | None = Field(default=None, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    password: str | None = Field(default=None, max_length=200)  # reset: a temporary password


def _user(u: User) -> dict:
    return {"id": str(u.id), "email": u.email, "username": u.username, "full_name": u.full_name, "role": u.role, "active": u.active,
            "must_change_password": u.must_change_password,
            "is_demo": u.is_demo, "all_stations": u.all_stations,
            "station_ids": [str(s.id) for s in u.stations],
            "stations": "All stations" if u.all_stations else ", ".join(sorted(s.code for s in u.stations)) or "None",
            "permissions": [{"currency": p.currency, "approve_limit": str(p.approve_limit) if p.approve_limit is not None else None,
                             "can_handoff": p.can_handoff} for p in sorted(u.permissions, key=lambda p: p.currency)]}


@router.get("/admin/users")
def admin_users(db: Db, q: str = "", user: User = ADMIN):
    query = select(User).order_by(User.full_name)
    if q:
        query = query.where(or_(User.email.ilike(f"%{q}%"), User.username.ilike(f"%{q}%"), User.full_name.ilike(f"%{q}%"),
                                User.role.ilike(f"%{q}%")))
    return [_user(u) for u in db.execute(query).unique().scalars()]


def _set_stations(db, target: User, ids: list[uuid.UUID]) -> None:
    found = db.execute(select(Station).where(Station.id.in_(ids))).scalars().all()
    if len(found) != len(set(ids)):
        raise HTTPException(422, "Unknown station")
    target.stations = list(found)


def _check_unique(db, username: str | None, email: str | None, exclude=None) -> None:
    if username:
        other = db.execute(select(User).where(func.lower(User.username) == username.lower())).scalar_one_or_none()
        if other is not None and other.id != exclude:
            raise HTTPException(409, f"The username {username} is already taken")
    if email:
        other = db.execute(select(User).where(User.email == email.lower())).scalar_one_or_none()
        if other is not None and other.id != exclude:
            raise HTTPException(409, f"{email} is already used by another person")


@router.post("/admin/users", status_code=201)
def create_user(body: UserIn, db: Db, user: User = ADMIN):
    if body.role not in ASSIGNABLE_ROLES:
        raise HTTPException(422, "Unknown role")
    if not body.username and not body.email:
        raise HTTPException(422, "Give the person a username, an email address, or both, to sign in with")
    _check_unique(db, body.username, body.email)
    check = temporary_password_problem if body.must_change_password else password_problem
    if problem := check(body.password):
        raise HTTPException(422, problem)
    target = User(email=body.email.lower() if body.email else None, username=body.username, full_name=body.full_name.strip(),
                  role=body.role, all_stations=body.all_stations, password_hash=hash_password(body.password),
                  must_change_password=body.must_change_password)
    _set_stations(db, target, body.station_ids)
    db.add(target)
    db.flush()
    audit(db, user, "user.created", "user", target.id, email=target.email, username=target.username, role=target.role,
          all_stations=target.all_stations, stations=[str(i) for i in body.station_ids])
    return {"id": str(target.id)}


@router.patch("/admin/users/{user_id}")
def update_user(user_id: uuid.UUID, body: UserPatch, db: Db, user: User = ADMIN):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(404, "Not found")
    changes = body.model_dump(exclude_unset=True, exclude={"password"}, mode="json")
    if body.role is not None:
        if body.role not in ASSIGNABLE_ROLES:
            raise HTTPException(422, "Unknown role")
        if target.id == user.id and body.role != "ADMIN":
            raise HTTPException(409, "You cannot remove your own administrator role")
        target.role = body.role
    if body.active is not None:
        if target.id == user.id and not body.active:
            raise HTTPException(409, "You cannot deactivate your own account")
        target.active = body.active
    if body.full_name is not None:
        target.full_name = body.full_name.strip()
    if body.all_stations is not None:
        target.all_stations = body.all_stations
    if body.station_ids is not None:
        _set_stations(db, target, body.station_ids)
    if body.permissions is not None:
        if len({p.currency for p in body.permissions}) != len(body.permissions):
            raise HTTPException(422, "One row per currency")
        if target.id == user.id:
            raise HTTPException(409, "You cannot change your own approval authority")
        target.permissions.clear()
        db.flush()
        target.permissions = [ApprovalPermission(**p.model_dump()) for p in body.permissions]
    if "username" in body.model_fields_set or "email" in body.model_fields_set:
        username = body.username if "username" in body.model_fields_set else target.username
        email = body.email.lower() if body.email else (None if "email" in body.model_fields_set else target.email)
        if not username and not email:
            raise HTTPException(422, "A person needs a username or an email address to sign in with")
        _check_unique(db, username, email, exclude=target.id)
        target.username, target.email = username, email
    if body.password is not None:
        if target.id == user.id:
            raise HTTPException(409, "Change your own password from the menu, not here")
        if problem := temporary_password_problem(body.password):
            raise HTTPException(422, problem)
        target.password_hash, target.failed_logins, target.locked_until = hash_password(body.password), 0, None
        target.must_change_password = True
        changes["password"] = "reset; must be changed at next sign-in"
    audit(db, user, "user.updated", "user", target.id, **changes)
    db.flush()
    return _user(target)


# ---- audit history ----

@router.get("/admin/audit")
def audit_history(db: Db, q: str = "", action: str = "", entity_type: str = "", date_from: date | None = None,
                  date_to: date | None = None, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                  user: User = ADMIN):
    query = select(AuditLog).order_by(AuditLog.id.desc())
    if q:
        query = query.where(or_(AuditLog.actor_email.ilike(f"%{q}%"), AuditLog.entity_id.ilike(f"%{q}%"),
                                AuditLog.action.ilike(f"%{q}%"), cast(AuditLog.detail, String).ilike(f"%{q}%")))
    if action:
        query = query.where(AuditLog.action.like(f"{action}%"))
    if entity_type:
        query = query.where(AuditLog.entity_type == entity_type)
    if date_from:
        query = query.where(AuditLog.at >= datetime.combine(date_from, datetime.min.time(), timezone.utc))
    if date_to:
        query = query.where(AuditLog.at < datetime.combine(date_to + timedelta(days=1), datetime.min.time(), timezone.utc))
    rows, total = _page(db, query, page, page_size)
    codes = dict(db.execute(select(Station.id, Station.code)).all())
    return {"items": [{"id": r.id, "at": r.at.isoformat(), "actor": r.actor_email, "action": r.action,
                       "entity_type": r.entity_type, "entity_id": r.entity_id, "station": codes.get(r.station_id),
                       "detail": r.detail, "request_id": r.request_id} for r in rows],
            "total": total, "page": page, "page_size": page_size}


# ---- background jobs ----

@router.get("/admin/jobs")
def jobs(db: Db, status: str = "FAILED", page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
         user: User = ADMIN):
    query = select(JobRun).order_by(JobRun.created_at.desc())
    if status == "STUCK":
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=10)
        query = query.where(JobRun.status.in_(("QUEUED", "RUNNING")), JobRun.updated_at < cutoff)
    elif status:
        query = query.where(JobRun.status == status)
    rows, total = _page(db, query, page, page_size)
    counts = dict(db.execute(select(JobRun.status, func.count()).group_by(JobRun.status)).all())
    return {"items": [{"id": str(j.id), "task_name": j.task_name, "args": j.args, "status": j.status,
                       "attempts": j.attempts, "last_error": j.last_error, "created_at": j.created_at.isoformat(),
                       "updated_at": j.updated_at.isoformat()} for j in rows],
            "total": total, "page": page, "page_size": page_size, "counts": counts}


@router.post("/admin/jobs/{job_id}/retry")
def retry_job(job_id: uuid.UUID, db: Db, user: User = ADMIN):
    job = db.execute(select(JobRun).where(JobRun.id == job_id).with_for_update()).scalar_one_or_none()
    if job is None or job.task_name not in HANDLERS:
        raise HTTPException(404, "Not found")
    if job.status == "SUCCEEDED":
        raise HTTPException(409, "This job already succeeded")
    job.status = "QUEUED"
    audit(db, user, "job.retried", "job", job.id, task=job.task_name)
    db.commit()
    dispatch(job.id)
    db.expire_all()
    return {"id": str(job_id), "status": db.get(JobRun, job_id).status}
