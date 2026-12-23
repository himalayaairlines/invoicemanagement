"""What each person needs to do now. One request, sized for a home page."""
from datetime import timedelta

from fastapi import APIRouter
from sqlalchemy import func, select

from ..deps import CurrentUser, Db, capabilities_for, station_ids
from ..models import Contract, FlightLog, JobRun, RateVersion, Station, TransitImport, User
from ..services import tax_reconcile, transit_check
from ..services.flights import local_today

router = APIRouter(tags=["home"])


def _count(db, query) -> int:
    return db.execute(select(func.count()).select_from(query.subquery())).scalar_one()


def _stations_for(db, user) -> list[Station]:
    query = select(Station).where(Station.active.is_(True)).order_by(Station.code)
    ids = station_ids(user)
    if ids is not None:
        query = query.where(Station.id.in_(ids))
    return list(db.execute(query).scalars())


def _flight_work(db, user, verify: bool) -> list[dict]:
    out = []
    for st in _stations_for(db, user):
        today = local_today(st)
        base = select(FlightLog.id).where(FlightLog.station_id == st.id)
        # Every day in the last 60 that still has records not verified, with what is outstanding.
        rows = db.execute(
            select(FlightLog.operating_date, FlightLog.status, func.count()).where(
                FlightLog.station_id == st.id, FlightLog.status != "VERIFIED", FlightLog.operating_date >= today - timedelta(days=60))
            .group_by(FlightLog.operating_date, FlightLog.status)).all()
        days: dict = {}
        for d, status, n in rows:
            key = {"DRAFT": "not_sent", "SUBMITTED": "waiting", "RETURNED": "returned"}[status]
            days.setdefault(d, {"date": d.isoformat(), "not_sent": 0, "waiting": 0, "returned": 0})[key] += n
        out.append({
            "station": {"id": str(st.id), "code": st.code, "name": st.name}, "local_today": today.isoformat(),
            "today_total": _count(db, base.where(FlightLog.operating_date == today)),
            "today_not_sent": _count(db, base.where(FlightLog.operating_date == today, FlightLog.status == "DRAFT")),
            "not_sent": _count(db, base.where(FlightLog.status == "DRAFT", FlightLog.operating_date < today)),
            "returned": _count(db, base.where(FlightLog.status == "RETURNED")),
            "waiting_for_manager": sum(v["waiting"] for v in days.values()),
            "dates": [days[d] for d in sorted(days, reverse=True)][:20],
            "is_manager": verify,
        })
    return out


def _admin_checklist(db, user) -> list[dict]:
    from ..models import Vendor
    demo_loaded = db.execute(select(User.id).where(User.is_demo.is_(True)).limit(1)).first() is not None
    # Only real records count towards being ready.
    stations = list(db.execute(select(Station).where(Station.active.is_(True), Station.is_demo.is_(False))).scalars())
    users = list(db.execute(select(User).where(User.active.is_(True), User.is_demo.is_(False))).scalars())
    admins = [u for u in users if u.role == "ADMIN"]
    by_role = {r: [u for u in users if u.role == r] for r in ("STATION_AGENT", "STATION_MANAGER")}
    managed = {s.id for u in by_role["STATION_MANAGER"] for s in u.stations}
    real_vendor = select(Vendor.id).where(Vendor.is_demo.is_(False))
    contracts = list(db.execute(select(Contract).where(Contract.active.is_(True), Contract.station_id.in_([s.id for s in stations]),
                                                       Contract.vendor_id.in_(real_vendor))).scalars())
    contracted = {c.station_id for c in contracts}
    contract_ids = [c.id for c in contracts]
    drafts = list(db.execute(select(RateVersion).where(RateVersion.status == "DRAFT", RateVersion.contract_id.in_(contract_ids))).scalars())
    approved = _count(db, select(RateVersion.id).where(RateVersion.status == "APPROVED", RateVersion.contract_id.in_(contract_ids)))
    unclear = [r for r in drafts if r.source_note.startswith("UNCLEAR")]
    mine = [r for r in drafts if r.created_by == user.id]
    codes = {s.id: s.code for s in stations}

    def item(key, title, done, detail, link, action):
        return {"key": key, "title": title, "done": done, "detail": detail, "link": link, "action": action}

    no_manager = sorted(codes[s.id] for s in stations if s.id not in managed)
    no_contract = sorted(codes[s.id] for s in stations if s.id not in contracted)
    demo = [item("demo", "Remove the demo data before real use", False,
                 "Demo stations, people and flights are loaded for testing. Remove them in one step when you are done.",
                 "/admin/jobs", "Open demo data")] if demo_loaded else []
    return demo + [
        item("stations", "Add your stations", bool(stations),
             f"{len(stations)} station(s)." if stations else "Add each airport you operate at, with its time zone.",
             "/admin/stations", "Open stations"),
        item("second_admin", "Add a second administrator", len(admins) >= 2,
             "Two administrators are set up." if len(admins) >= 2 else
             "Rates need two people: one enters them, the other checks and approves them.", "/admin/users", "Open users"),
        item("contracts", "Load each station's handling agreement", bool(stations) and not no_contract,
             "Every station has a contract." if stations and not no_contract else
             (f"No contract yet for: {', '.join(no_contract)}." if stations else "Add stations first.") +
             " The Qatar Aviation Services Doha agreement can be loaded with one button.", "/admin/contracts", "Open contracts"),
        item("rates", "Approve the contract rates", approved > 0 and not drafts,
             (f"{len(drafts)} rate(s) wait for approval" + (f"; {len(mine)} of them you entered, so another administrator must approve those" if mine else "") + ". "
              if drafts else f"{approved} approved rate(s). ") +
             (f"{len(unclear)} could not be read from the scanned agreement: correct them from the signed copy first." if unclear else ""),
             "/admin/rates", "Open rates"),
        item("station_people", "Add station staff and a sector manager per station",
             bool(stations) and bool(by_role["STATION_AGENT"]) and not no_manager,
             f"{len(by_role['STATION_AGENT'])} station staff, {len(by_role['STATION_MANAGER'])} sector manager(s)." +
             (f" No sector manager yet for: {', '.join(no_manager)}." if no_manager and stations else ""), "/admin/users", "Open users"),
    ]


def _transit_work(db, user) -> list[dict]:
    """Months with H9 reports imported whose check finds differences, for the last three months imported."""
    out = []
    for st in _stations_for(db, user):
        if st.code not in transit_check.SPLIT_STATIONS:
            continue
        for m in tax_reconcile.months_with_data(db, st)[:3]:
            result = tax_reconcile.full_check(db, st, m)
            if result["open_errors"]:
                open_ = [i for i in result["issues"] if i["level"] == "error" and i["status"] not in tax_reconcile.CLOSED]
                out.append({"station": {"id": str(st.id), "code": st.code}, "month": m.isoformat(), "errors": result["open_errors"],
                            "days": len({i["date"] for i in open_ if i["flight"]}),
                            "invoice": sum(1 for i in open_ if i["source"] == "invoice")})
    return out


def _summary_work(db) -> list[dict]:
    """Invoices uploaded in the station summary (the last 90 days) whose lines differ from the flight log and that are
    not verified yet."""
    from datetime import datetime, timezone

    from ..models import SummaryUpload
    from ..services import station_summary as ss
    since = datetime.now(timezone.utc) - timedelta(days=90)
    out = []
    ups = db.execute(select(SummaryUpload).where(SummaryUpload.uploaded_at >= since).order_by(SummaryUpload.uploaded_at.desc()).limit(12)).scalars().all()
    for up in ups:
        st = db.get(Station, up.station_id)
        if st is None:
            continue
        data = ss.build(db, st, up.kind, up.period_from, up.period_to)
        if data["differences"] and up.verified_at is None:
            out.append({"station": {"id": str(st.id), "code": st.code}, "kind": up.kind, "kind_label": ss.KIND_LABEL.get(up.kind, up.kind),
                        "invoice_no": up.invoice_no or up.file_name, "from": up.period_from.isoformat(), "to": up.period_to.isoformat(),
                        "lines": data["differences"], "difference": data["totals"]["difference"], "remarks": up.remarks or ""})
    return out


@router.get("/home")
def home(db: Db, user: CurrentUser):
    caps = capabilities_for(user)
    out: dict = {"role": user.role, "first_name": user.full_name.split(" ")[0]}
    if "flight_log.edit" in caps:
        out["flights"] = _flight_work(db, user, verify="flight_log.return" in caps)
    if "flight_log.view" in caps:
        out["transit"] = _transit_work(db, user)
    if "admin" in caps:
        checklist = _admin_checklist(db, user)
        drafts = db.execute(select(RateVersion).where(RateVersion.status == "DRAFT")).scalars().all()
        out["summary"] = _summary_work(db)
        out["admin"] = {
            "checklist": checklist, "done": sum(i["done"] for i in checklist), "total": len(checklist),
            "rates_you_can_approve": sum(1 for r in drafts if r.created_by != user.id and not r.source_note.startswith("UNCLEAR")),
            "failed_jobs": _count(db, select(JobRun.id).where(JobRun.status == "FAILED")),
        }
    return out
