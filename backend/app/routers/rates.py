"""Rate sheet per station (fixed by the contract team) and the actual cost of flights as per contract."""
import io
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field
from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import select

from ..deps import Db, audit, ensure_scope, require
from ..models import Contract, FlightLog, RateAdjustment, RateVersion, ServiceType, Station, User
from ..services.costing import RateBook, cost_flight
from .admin import _contract, _rate

router = APIRouter(tags=["rates"])
VIEW_RATES = require("rates.view")
VIEW_COSTS = require("costs.view")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_DAYS = 92


def _names(db) -> dict:
    names: dict = dict(db.execute(select(User.id, User.full_name)).all())
    for st in db.execute(select(ServiceType)).scalars():
        names["svc:" + st.code], names["sec:" + st.code] = st.name, st.sgha_section
    return names


@router.get("/ratesheet")
def rate_sheet(db: Db, station_id: uuid.UUID, on: date | None = None, user: User = VIEW_RATES):
    """Every contract of the station with, per service, the rate in force on the date and all its versions."""
    station = db.get(Station, station_id)
    if station is None:
        raise HTTPException(404, "Not found")
    ensure_scope(user, station.id)
    on = on or date.today()
    names = _names(db)
    types = {s.code: s for s in db.execute(select(ServiceType)).scalars()}
    out = []
    kinds = {"AIRPORT": 0, "GROUND_HANDLING": 1}          # the airport invoice first, then the ground handling invoice
    contracts = sorted(db.execute(select(Contract).where(Contract.station_id == station.id).order_by(Contract.valid_from)).scalars(),
                       key=lambda c: kinds.get(c.invoice_kind, 2))
    for c in contracts:
        versions = db.execute(select(RateVersion).where(RateVersion.contract_id == c.id, RateVersion.status != "RETIRED")
                              .order_by(RateVersion.service_code, RateVersion.mtow_from_kg, RateVersion.effective_from.desc())).scalars().all()
        by_service: dict[str, list] = defaultdict(list)
        for r in versions:
            by_service[r.service_code].append(r)
        services = []
        for code in sorted(by_service, key=lambda k: (types[k].sort_order if k in types else 0, k)):
            rs = by_service[code]
            in_force = [r for r in rs if r.status == "APPROVED" and r.effective_from <= on and (r.effective_to is None or r.effective_to >= on)]
            st = types.get(code)
            services.append({"code": code, "name": st.name if st else code, "unit": st.unit if st else "",
                             "section": st.sgha_section if st else "", "category": st.category if st else "",
                             "in_force": [_rate(r, names) for r in in_force],
                             "drafts": [_rate(r, names) for r in rs if r.status == "DRAFT"],
                             "versions": [_rate(r, names) for r in rs]})
        adjustments = db.execute(select(RateAdjustment).where(RateAdjustment.contract_id == c.id)
                                 .order_by(RateAdjustment.sort_order, RateAdjustment.code)).scalars().all()
        out.append({**_contract(c), "in_force": c.active and c.valid_from <= on and (c.valid_to is None or c.valid_to >= on),
                    "services": services, "drafts": sum(len(s["drafts"]) for s in services),
                    "adjustable_services": [s["name"] for code, s in ((x["code"], x) for x in services)
                                            if code in types and types[code].adjustable],
                    "adjustments": [_adjustment(a) for a in adjustments]})
    return {"station": {"id": str(station.id), "code": station.code, "name": station.name}, "on": on.isoformat(), "contracts": out}


def _adjustment(a: RateAdjustment) -> dict:
    return {"id": str(a.id), "code": a.code, "label": a.label, "percent": f"{a.percent.normalize():f}",
            "condition": a.condition, "active": a.active, "source_note": a.source_note}


class AdjustmentPatch(BaseModel):
    label: str | None = Field(default=None, min_length=2, max_length=120)
    percent: Decimal | None = Field(default=None, ge=-100, le=1000, decimal_places=3)
    active: bool | None = None
    reason: str = Field(min_length=3, max_length=200)


@router.patch("/admin/rate-adjustments/{adjustment_id}")
def update_adjustment(adjustment_id: uuid.UUID, body: AdjustmentPatch, db: Db, user: User = require("rates.manage")):
    """The contract team changes a handling-charge adjustment (for example switches the promotional
    discount on at a station, or corrects a percentage). Every change is kept in the audit history."""
    a = db.get(RateAdjustment, adjustment_id)
    if a is None:
        raise HTTPException(404, "Not found")
    contract = db.get(Contract, a.contract_id)
    changes = {k: v for k, v in body.model_dump(exclude_none=True).items() if k != "reason"}
    before = {k: str(getattr(a, k)) for k in changes}
    for k, v in changes.items():
        setattr(a, k, v)
    audit(db, user, "rate_adjustment.updated", "rate_adjustment", a.id, contract.station_id if contract else None,
          code=a.code, contract=contract.reference if contract else None, before=before,
          after={k: str(v) for k, v in changes.items()}, reason=body.reason.strip())
    return _adjustment(a)


@router.get("/flight-logs/{log_id}/cost")
def flight_cost(log_id: uuid.UUID, db: Db, user: User = VIEW_COSTS):
    log = db.get(FlightLog, log_id)
    if log is None:
        raise HTTPException(404, "Not found")
    ensure_scope(user, log.station_id)
    book = RateBook(db, log.station_id, log.operating_date, log.operating_date)
    return cost_flight(book, log)


def _costs(db, user: User, station_id: uuid.UUID, date_from: date, date_to: date, verified_only: bool):
    station = db.get(Station, station_id)
    if station is None:
        raise HTTPException(404, "Not found")
    ensure_scope(user, station.id)
    if date_to < date_from or (date_to - date_from) > timedelta(days=MAX_DAYS):
        raise HTTPException(422, f"Choose a period of at most {MAX_DAYS} days")
    query = select(FlightLog).where(FlightLog.station_id == station.id, FlightLog.operating_date >= date_from,
                                    FlightLog.operating_date <= date_to).order_by(FlightLog.operating_date, FlightLog.scheduled_at)
    if verified_only:
        query = query.where(FlightLog.status == "VERIFIED")
    logs = db.execute(query).scalars().all()
    book = RateBook(db, station.id, date_from, date_to)
    return station, [(log, cost_flight(book, log)) for log in logs]


@router.get("/costs")
def costs(db: Db, station_id: uuid.UUID, date_from: date, date_to: date, verified_only: bool = True, user: User = VIEW_COSTS):
    """Actual cost per flight as per contract, with totals per currency (never added across currencies)."""
    station, rows = _costs(db, user, station_id, date_from, date_to, verified_only)
    totals: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"subtotal": Decimal(0), "tax": Decimal(0), "total": Decimal(0)})
    flights = []
    for log, cost in rows:
        for g in cost["by_contract"]:
            t = totals[g["currency"]]
            for k in ("subtotal", "tax", "total"):
                t[k] += Decimal(g[k])
        flights.append({"id": str(log.id), "operating_date": log.operating_date.isoformat(), "flight_number": log.flight_number,
                        "movement": log.movement, "status": log.status, "aircraft_type": log.aircraft_type,
                        "flight_type": log.flight_type, "mtow_kg": log.mtow_kg,
                        "amounts": [{k: g[k] for k in ("currency", "contract", "subtotal", "tax", "total")} for g in cost["by_contract"]],
                        "problems": cost["problems"]})
    return {"station": station.code, "date_from": date_from.isoformat(), "date_to": date_to.isoformat(),
            "verified_only": verified_only, "flights": flights,
            "totals": [{"currency": cur, **{k: f"{v:.2f}" for k, v in t.items()}} for cur, t in sorted(totals.items())],
            "flights_with_problems": sum(1 for f in flights if f["problems"])}


@router.get("/costs/export")
def costs_export(db: Db, station_id: uuid.UUID, date_from: date, date_to: date, verified_only: bool = True,
                 user: User = VIEW_COSTS):
    station, rows = _costs(db, user, station_id, date_from, date_to, verified_only)
    wb = Workbook()
    ws = wb.active
    ws.title = "Cost lines"
    head = ["Station", "Date", "Flight", "Movement", "Status", "Contract", "Currency", "Service", "Quantity used",
            "Chargeable", "Basis", "Rate or %", "Of", "Amount"]
    ws.append(head)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    summary = wb.create_sheet("Flights")
    summary.append(["Station", "Date", "Flight", "Movement", "Status", "Contract", "Currency", "Subtotal", "Tax", "Total", "Problems"])
    for cell in summary[1]:
        cell.font = Font(bold=True)
    for log, cost in rows:
        base = [station.code, log.operating_date.isoformat(), log.flight_number, log.movement, log.status]
        for g in cost["by_contract"]:
            for line in g["lines"]:
                ws.append(base + [g["contract"], g["currency"], line["service"], float(line["quantity"]), float(line["chargeable"]),
                                  "Percent" if line["basis"] == "PERCENT" else "Per unit", float(line["rate"]),
                                  line.get("of", line.get("band", "")), float(line["amount"])])
            if g["tax_pct"]:
                ws.append(base + [g["contract"], g["currency"], f"{g['tax_name']} {g['tax_pct']}%", None, None, "Tax",
                                  float(g["tax_pct"]), "subtotal", float(g["tax"])])
            summary.append(base + [g["contract"], g["currency"], float(g["subtotal"]), float(g["tax"]), float(g["total"]),
                                   "; ".join(f"{p['service']}: {p['problem']}" for p in cost["problems"])])
        if not cost["by_contract"]:
            summary.append(base + [None, None, None, None, None, "; ".join(f"{p['service']}: {p['problem']}" for p in cost["problems"])])
    buf = io.BytesIO()
    wb.save(buf)
    audit(db, user, "costs.exported", "station", station.id, station.id, date_from=date_from, date_to=date_to, flights=len(rows))
    return Response(buf.getvalue(), media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="costs-{station.code}-{date_from}-{date_to}.xlsx"'})
