"""The administrators' dashboard: every station at a glance (invoices uploaded and verified, disputes and money
recovered, missing invoices, duplicates, expiring agreements and guarantees), and the month-end accruals."""
import io
from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import func, select

from ..deps import Db, require
from ..models import FlightLog, InvoiceDispute, Station, SummaryUpload, User
from ..services import controls
from .disputes import ACTIVE, _names, as_dict, totals

router = APIRouter(tags=["dashboard"])
MONTH = Query(None, pattern=r"^\d{4}-\d{2}$")


def _ym(month: str | None) -> tuple[int, int]:
    if not month:
        t = date.today()
        return t.year, t.month
    y, m = (int(x) for x in month.split("-"))
    if not 1 <= m <= 12:
        raise HTTPException(422, "Month is YYYY-MM.")
    return y, m


@router.get("/dashboard")
def dashboard(db: Db, user: User = require("admin")):
    today = date.today()
    stations = controls._stations(db)
    ups = list(db.execute(select(SummaryUpload)).scalars())
    names = _names(db)
    disputes = [as_dict(d, names, st) for d, st in db.execute(
        select(InvoiceDispute, Station).join(Station, Station.id == InvoiceDispute.station_id)).all()]
    missing = controls.missing_invoices(db, today)
    dups = controls.duplicates(db)
    exp = controls.expiries(db, today)
    flights = dict(db.execute(select(FlightLog.station_id, func.count()).where(
        FlightLog.operating_date >= date(today.year, today.month, 1)).group_by(FlightLog.station_id)).all())
    per = []
    for st in stations:
        mine = [u for u in ups if u.station_id == st.id]
        d_open = [d for d in disputes if d["station"]["id"] == str(st.id) and d["status"] in ACTIVE]
        miss = [m for m in missing if m["station"]["id"] == str(st.id)]
        dup = [x for x in dups if x["station"]["id"] == str(st.id)]
        exps = [x for x in exp if x["station"]["id"] == str(st.id)]
        unverified = sum(1 for u in mine if u.verified_at is None)
        level = ("red" if miss or dup or any(x["expired"] for x in exps) else
                 "amber" if unverified or d_open or exps else "green" if mine else "grey")
        per.append({"id": str(st.id), "code": st.code, "name": st.name, "invoices": len(mine),
                    "verified": len(mine) - unverified, "unverified": unverified, "open_disputes": len(d_open),
                    "missing": len(miss), "duplicates": len(dup), "expiring": len(exps),
                    "flights_this_month": flights.get(st.id, 0), "level": level,
                    "kinds": [{"kind": k, "agent": (controls.ss.FORMATS.get((st.code, k)) or {}).get("agent") or controls.ss.KIND_LABEL.get(k, k)}
                              for k in controls._kinds(db, st)]})
    month_start = date(today.year, today.month, 1)
    recovered_by_month: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for d in disputes:
        if d["status"] == "CREDITED" and d["credit_date"]:
            recovered_by_month[d["credit_date"][:7]][d["currency"]] += Decimal(d["credit_amount"] or 0)
    aging = [d for d in disputes if d["status"] in ACTIVE and (d["age_days"] or 0) > 30]
    return {
        "today": today.isoformat(),
        "kpis": {
            "invoices": len(ups), "verified": sum(1 for u in ups if u.verified_at is not None),
            "unverified": sum(1 for u in ups if u.verified_at is None),
            "uploaded_this_month": sum(1 for u in ups if u.uploaded_at.date() >= month_start),
            "verified_this_month": sum(1 for u in ups if u.verified_at and u.verified_at.date() >= month_start),
            "open_disputes": sum(1 for d in disputes if d["status"] in ACTIVE), "disputes_over_30_days": len(aging),
            "missing": len(missing), "duplicates": len(dups), "expiring": len(exp),
            "expired": sum(1 for x in exp if x["expired"]),
        },
        "money": totals(disputes),
        "recovered_by_month": [{"month": m, "amounts": [{"currency": c, "amount": f"{v:.2f}"} for c, v in sorted(cur.items())]}
                               for m, cur in sorted(recovered_by_month.items())],
        "stations": per, "missing": missing, "duplicates": dups, "expiries": exp,
        "disputes": sorted([d for d in disputes if d["status"] in ACTIVE], key=lambda d: -(d["age_days"] or 0))[:12],
        "by_month": controls.invoice_counts(db)[-12:],
    }


@router.get("/controls/accruals")
def accruals(db: Db, month: str | None = MONTH, user: User = require("admin")):
    return controls.accruals(db, *_ym(month))


@router.get("/controls/accruals.xlsx")
def accruals_xlsx(db: Db, month: str | None = MONTH, user: User = require("admin")):
    a = controls.accruals(db, *_ym(month))
    wb = Workbook()
    ws = wb.active
    ws.title = f"Accruals {a['month']}"
    ws.append(["Station", "Service", "Agent", "Currency", "Invoices uploaded", "Invoiced", "Days not invoiced",
               "Flights not invoiced", "Accrual (flight log at agreement rates)"])
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3864")
    for r in a["rows"]:
        ws.append([r["station"]["code"], r["kind_label"], r["agent"], r["currency"], r["invoices"], float(r["invoiced"]),
                   r["days_not_invoiced"], r["flights_not_invoiced"], float(r["accrual"])])
    ws.append([])
    for t in a["totals"]:
        ws.append(["Total", "", "", t["currency"], "", "", "", "", float(t["accrual"])])
    for col, w in zip("ABCDEFGHI", (8, 16, 20, 9, 10, 14, 10, 10, 20)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        for c in (row[5], row[8]):
            c.number_format = "#,##0.00"
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="Accruals_{a["month"]}.xlsx"'})
