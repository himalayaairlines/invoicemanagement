"""Controls over the invoices at every station:

- missing invoices: an agent's invoice for a period with flights in the flight log, not uploaded some days after the
  period ended (MATAR, Dubai Airports and NAC bill in two halves; the others by month);
- month-end accruals: the cost of the month's flights (priced at the agreement rates) on days no uploaded invoice covers;
- duplicates: the same flight on two uploaded invoices of the same station and service, invoices over the same days,
  or the same invoice number uploaded twice;
- expiry alerts: agreements and the agents' bank guarantees ending soon or already ended (from the agreement, or as an
  invoice prints it).
"""
import re
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Contract, FlightLog, Station, SummaryUpload
from . import station_summary as ss


def currency_of(db: Session, station_id, kind: str) -> str:
    rows = db.execute(select(Contract.currency, Contract.invoice_kind).where(Contract.station_id == station_id,
                                                                            Contract.active.is_(True))).all()
    for cur, k in rows:
        if k == kind:
            return cur
    return rows[0][0] if rows else ""


def _kinds(db: Session, station: Station) -> list[str]:
    found = set(db.execute(select(Contract.invoice_kind).where(Contract.station_id == station.id)).scalars()) - {None, ""}
    return sorted(found) or ["GROUND_HANDLING"]


def _stations(db: Session) -> list[Station]:
    """The active stations; the demonstration stations only on a system that has no others."""
    every = list(db.execute(select(Station).where(Station.active.is_(True)).order_by(Station.code)).scalars())
    real = [s for s in every if not s.is_demo]
    return real or every


def periods(code: str, kind: str, year: int, month: int) -> list[tuple[date, date]]:
    """The periods the agent bills for a month: two halves where it bills that way, else the month."""
    last = monthrange(year, month)[1]
    half = (ss.FORMATS.get((code, kind)) or {}).get("half")
    if half:
        return [(date(year, month, 1), date(year, month, half)), (date(year, month, half + 1), date(year, month, last))]
    return [(date(year, month, 1), date(year, month, last))]


def _covered(ups: list[SummaryUpload]) -> set[date]:
    days: set[date] = set()
    for u in ups:
        d = u.period_from
        while d <= u.period_to:
            days.add(d)
            d += timedelta(days=1)
    return days


def _months_back(today: date, n: int) -> list[tuple[int, int]]:
    y, m, out = today.year, today.month, []
    for _ in range(n):
        out.append((y, m))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return out


def _uploads(db: Session) -> dict[tuple, list[SummaryUpload]]:
    by: dict[tuple, list[SummaryUpload]] = defaultdict(list)
    for u in db.execute(select(SummaryUpload)).scalars():
        by[(u.station_id, u.kind)].append(u)
    return by


def _flight_days(db: Session, since: date) -> dict:
    out: dict = defaultdict(set)
    for sid, d in db.execute(select(FlightLog.station_id, FlightLog.operating_date).where(FlightLog.operating_date >= since)).all():
        out[sid].add(d)
    return out


def missing_invoices(db: Session, today: date | None = None, grace_days: int = 10, months: int = 3) -> list[dict]:
    today = today or date.today()
    ups = _uploads(db)
    since = date(*_months_back(today, months)[-1], 1)
    flights = _flight_days(db, since)
    out = []
    for st in _stations(db):
        for kind in _kinds(db, st):
            covered = _covered(ups.get((st.id, kind), []))
            agent = (ss.FORMATS.get((st.code, kind)) or {}).get("agent") or ss.KIND_LABEL.get(kind, kind)
            for y, m in reversed(_months_back(today, months)):
                for p_from, p_to in periods(st.code, kind, y, m):
                    due = p_to + timedelta(days=grace_days)
                    if due >= today:
                        continue
                    flown = sorted(d for d in flights.get(st.id, ()) if p_from <= d <= p_to)
                    if not flown:
                        continue
                    gap = [d for d in flown if d not in covered]
                    if not gap:
                        continue
                    out.append({"station": {"id": str(st.id), "code": st.code}, "kind": kind,
                                "kind_label": ss.KIND_LABEL.get(kind, kind), "agent": agent,
                                "period_from": p_from.isoformat(), "period_to": p_to.isoformat(),
                                "days_with_flights": len(gap), "days_late": (today - due).days,
                                "partly": len(gap) < len(flown)})
    return sorted(out, key=lambda r: (-r["days_late"], r["station"]["code"]))


def accruals(db: Session, year: int, month: int) -> dict:
    """The cost of the month's flights on days no uploaded invoice covers, by station and service."""
    p_from, p_to = date(year, month, 1), date(year, month, monthrange(year, month)[1])
    ups = _uploads(db)
    flights = _flight_days(db, p_from)
    rows = []
    for st in _stations(db):
        days = sorted(d for d in flights.get(st.id, ()) if p_from <= d <= p_to)
        if not days:
            continue
        for kind in _kinds(db, st):
            mine = [u for u in ups.get((st.id, kind), []) if u.period_to >= p_from and u.period_from <= p_to]
            covered = _covered(mine)
            gap = [d for d in days if d not in covered]
            accrual, flown = Decimal(0), 0
            # consecutive uncovered days are priced together
            runs: list[list[date]] = []
            for d in gap:
                if runs and (d - runs[-1][-1]).days <= 1:
                    runs[-1].append(d)
                else:
                    runs.append([d])
            for run in runs:
                data = ss.build(db, st, kind, run[0], run[-1])
                accrual += Decimal(data["totals"]["system"])
                flown += data["flights_in_log"]
            invoiced = sum((Decimal(str(((u.data or {}).get("grand_total") or {}).get("total") or 0)) for u in mine), Decimal(0))
            rows.append({"station": {"id": str(st.id), "code": st.code}, "kind": kind, "kind_label": ss.KIND_LABEL.get(kind, kind),
                         "agent": (ss.FORMATS.get((st.code, kind)) or {}).get("agent") or "",
                         "currency": currency_of(db, st.id, kind), "invoices": len(mine), "invoiced": f"{invoiced:.2f}",
                         "days_not_invoiced": len(gap), "flights_not_invoiced": flown, "accrual": f"{accrual:.2f}",
                         "fully_invoiced": not gap})
    by_cur: dict[str, Decimal] = defaultdict(Decimal)
    for r in rows:
        by_cur[r["currency"] or "?"] += Decimal(r["accrual"])
    return {"month": f"{year}-{month:02d}", "rows": rows,
            "totals": [{"currency": c, "accrual": f"{v:.2f}"} for c, v in sorted(by_cur.items()) if v]}


def _flight_keys(u: SummaryUpload) -> list[tuple[str, str]]:
    out = []
    for b in (u.data or {}).get("flights", []):
        if b.get("whole_period"):
            continue
        when = (b.get("sta") or b.get("std") or "")[:10]
        names = "/".join(sorted(re.sub(r"\s+", "", x).upper() for x in (b.get("flight_in"), b.get("flight_out")) if x))
        if when and names:
            out.append((when, names))
    return out


def duplicates(db: Session, since: date | None = None) -> list[dict]:
    since = since or date.today() - timedelta(days=400)
    ups = [u for u in db.execute(select(SummaryUpload).where(SummaryUpload.period_to >= since)).scalars()]
    codes = {s.id: s.code for s in db.execute(select(Station)).scalars()}
    out: list[dict] = []

    def ref(u: SummaryUpload) -> dict:
        return {"id": str(u.id), "invoice_no": u.invoice_no or u.file_name, "period_from": u.period_from.isoformat(),
                "period_to": u.period_to.isoformat()}

    # the same invoice number twice
    by_no: dict[str, list[SummaryUpload]] = defaultdict(list)
    for u in ups:
        if u.invoice_no:
            for part in u.invoice_no.split("/"):
                if part.strip():
                    by_no[part.strip().upper()].append(u)
    for no, us in by_no.items():
        if len({u.id for u in us}) > 1:
            out.append({"type": "Same invoice number", "station": {"id": str(us[0].station_id), "code": codes.get(us[0].station_id, "")},
                        "kind": us[0].kind, "kind_label": ss.KIND_LABEL.get(us[0].kind, us[0].kind),
                        "detail": f"Invoice {no} is uploaded {len(us)} times", "uploads": [ref(u) for u in us]})
    groups: dict[tuple, list[SummaryUpload]] = defaultdict(list)
    for u in ups:
        groups[(u.station_id, u.kind)].append(u)
    for (sid, kind), us in groups.items():
        # the same flight on two invoices
        seen: dict[tuple, list[SummaryUpload]] = defaultdict(list)
        for u in us:
            for k in set(_flight_keys(u)):
                seen[k].append(u)
        twice = {k: v for k, v in seen.items() if len(v) > 1}
        pairs: dict[tuple, list[tuple]] = defaultdict(list)
        for k, v in twice.items():
            pairs[tuple(sorted(str(u.id) for u in v))].append(k)
        for ids, keys in pairs.items():
            vs = [u for u in us if str(u.id) in ids]
            keys.sort()
            out.append({"type": "Same flight on two invoices", "station": {"id": str(sid), "code": codes.get(sid, "")}, "kind": kind,
                        "kind_label": ss.KIND_LABEL.get(kind, kind),
                        "detail": f"{len(keys)} flight(s) billed on both, e.g. "
                                  + ", ".join(f"{date.fromisoformat(d):%d %b} {n}" for d, n in keys[:4]),
                        "uploads": [ref(u) for u in vs]})
        # invoices for the whole period over the same days
        whole = [u for u in us if any(b.get("whole_period") for b in (u.data or {}).get("flights", []))]
        for i, a in enumerate(whole):
            for b in whole[i + 1:]:
                lo, hi = max(a.period_from, b.period_from), min(a.period_to, b.period_to)
                if lo <= hi:
                    out.append({"type": "Invoices over the same days", "station": {"id": str(sid), "code": codes.get(sid, "")},
                                "kind": kind, "kind_label": ss.KIND_LABEL.get(kind, kind),
                                "detail": f"Both cover {lo:%d %b} to {hi:%d %b %Y}", "uploads": [ref(a), ref(b)]})
        # within one upload (NAC's two invoices over the same days)
        for u in us:
            for w in u.warnings or []:
                if "billed twice" in w:
                    out.append({"type": "Invoices over the same days", "station": {"id": str(sid), "code": codes.get(sid, "")},
                                "kind": kind, "kind_label": ss.KIND_LABEL.get(kind, kind), "detail": w, "uploads": [ref(u)]})
    return out


def expiries(db: Session, today: date | None = None, within_days: int = 60) -> list[dict]:
    today = today or date.today()
    soon = today + timedelta(days=within_days)
    out = []

    def row(what: str, st: Station, ref: str, until: date, note: str = "") -> dict:
        left = (until - today).days
        return {"what": what, "station": {"id": str(st.id), "code": st.code}, "reference": ref, "until": until.isoformat(),
                "days_left": left, "expired": left < 0, "note": note}
    shown = {s.id for s in _stations(db)}
    for c in db.execute(select(Contract).where(Contract.active.is_(True))).scalars():
        if c.station_id not in shown:
            continue
        if c.valid_to and c.valid_to <= soon:
            out.append(row("Agreement", c.station, c.reference, c.valid_to, c.vendor.name if c.vendor else ""))
        if c.guarantee_until and c.guarantee_until <= soon:
            out.append(row("Bank guarantee", c.station, c.reference, c.guarantee_until, c.guarantee_note))
    # as an invoice prints it (NAC: "Bank Guarantee amounting NPR … valid until 26 May 2026"), the latest invoice only
    latest: dict = {}
    for u in db.execute(select(SummaryUpload).order_by(SummaryUpload.period_to)).scalars():
        g = (u.data or {}).get("guarantee_until")
        if g:
            latest[(u.station_id, u.kind)] = (u, g)
    stations = {s.id: s for s in db.execute(select(Station)).scalars()}
    for (sid, kind), (u, g) in latest.items():
        until = date.fromisoformat(g)
        if until <= soon and sid in shown:
            out.append(row("Bank guarantee (as printed on the invoice)", stations[sid], u.invoice_no or u.file_name, until,
                           (u.data or {}).get("guarantee_text") or ""))
    return sorted(out, key=lambda r: r["days_left"])


def invoice_counts(db: Session) -> list[dict]:
    """Uploaded and verified invoices by month (of the invoice period's start)."""
    month = func.to_char(SummaryUpload.period_from, "YYYY-MM")
    rows = db.execute(select(month, func.count(), func.count(SummaryUpload.verified_at)).group_by(month).order_by(month)).all()
    return [{"month": m, "uploaded": n, "verified": v} for m, n, v in rows]
