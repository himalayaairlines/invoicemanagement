"""Verified invoices (administrators, the verification staff): every invoice uploaded to Invoice reconciliation, at all
stations, both services (airport and ground handling) and all months, with who verified it and when, its remarks, and
its history from the audit trail (uploaded, remarks changed, verified, verified undone)."""
import io
import uuid
from collections import defaultdict
from datetime import date

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import or_, select

from ..deps import Db, require
from ..models import AuditLog, Station, SummaryUpload, User
from ..services.station_summary import KIND_LABEL

router = APIRouter(prefix="/verified-invoices", tags=["verified invoices"])
ACTIONS = ("summary.uploaded", "summary.reviewed", "summary.removed")


def _month(s: str | None, end: bool = False) -> date | None:
    if not s:
        return None
    try:
        y, m = (int(x) for x in s.split("-")[:2])
        if end:
            return date.fromordinal(date(y + (m == 12), m % 12 + 1, 1).toordinal() - 1)
        return date(y, m, 1)
    except (ValueError, TypeError):
        raise HTTPException(422, "Months are written YYYY-MM.") from None


def _history(db: Db, ups: list[SummaryUpload]) -> dict[uuid.UUID, list[dict]]:
    """Each invoice's events from the audit trail: by its upload id, or (older entries) by station, service and number."""
    out: dict[uuid.UUID, list[dict]] = defaultdict(list)
    if not ups:
        return out
    by_id = {str(u.id): u for u in ups}
    by_no = {(u.station_id, u.kind, u.invoice_no): u for u in ups if u.invoice_no}
    rows = db.execute(select(AuditLog).where(AuditLog.action.in_(ACTIONS),
                                             AuditLog.station_id.in_({u.station_id for u in ups})).order_by(AuditLog.at)).scalars()
    names = {u.id: u.full_name for u in db.execute(select(User)).scalars()}
    for a in rows:
        d = a.detail or {}
        up = by_id.get(d.get("upload_id") or "")
        if up is None and not d.get("upload_id"):
            up = by_no.get((a.station_id, d.get("kind"), d.get("invoice_no")))
            # an older entry about an earlier upload of the same number counts only from this upload on
            if up is not None and a.action != "summary.reviewed" and a.at < up.uploaded_at.replace(microsecond=0):
                up = None
        if up is None:
            continue
        who = names.get(a.actor_id, a.actor_email)
        if a.action == "summary.uploaded":
            what = f"Uploaded {d.get('file') or ''}".strip() + (" (replacing an earlier upload)" if d.get("replaced") else "")
            out[up.id].append({"at": a.at.isoformat(), "by": who, "event": "Uploaded", "detail": what})
            continue
        if a.action == "summary.removed":
            continue
        before, after = d.get("before") or {}, d.get("after") or {}
        if after.get("verified") and not before.get("verified"):
            n = d.get("differences")
            out[up.id].append({"at": a.at.isoformat(), "by": who, "event": "Verified",
                               "detail": ". ".join(x for x in (
                                   f"{n} line(s) differed from the flight log" if n else "Matched the flight log" if n == 0 else "",
                                   f"Remarks: {after.get('remarks')}" if after.get("remarks") else "") if x)})
        elif before.get("verified") and not after.get("verified"):
            out[up.id].append({"at": a.at.isoformat(), "by": who, "event": "Verified undone", "detail": ""})
        if (before.get("remarks") or "") != (after.get("remarks") or "") and not (after.get("verified") and not before.get("verified")):
            out[up.id].append({"at": a.at.isoformat(), "by": who, "event": "Remarks",
                               "detail": after.get("remarks") or "(remarks cleared)"})
    return out


def _rows(db: Db, station_id: uuid.UUID | None, kind: str | None, month_from: str | None, month_to: str | None,
          status: str, verified_by: uuid.UUID | None, q: str | None) -> list[dict]:
    sel = select(SummaryUpload, Station).join(Station, Station.id == SummaryUpload.station_id)
    if station_id:
        sel = sel.where(SummaryUpload.station_id == station_id)
    if kind:
        sel = sel.where(SummaryUpload.kind == kind)
    f, t = _month(month_from), _month(month_to, end=True)
    if f:
        sel = sel.where(SummaryUpload.period_to >= f)
    if t:
        sel = sel.where(SummaryUpload.period_from <= t)
    if status == "verified":
        sel = sel.where(SummaryUpload.verified_at.is_not(None))
    elif status == "not_verified":
        sel = sel.where(SummaryUpload.verified_at.is_(None))
    if verified_by:
        sel = sel.where(SummaryUpload.verified_by == verified_by)
    if q and q.strip():
        like = f"%{q.strip()}%"
        sel = sel.where(or_(SummaryUpload.invoice_no.ilike(like), SummaryUpload.file_name.ilike(like), SummaryUpload.remarks.ilike(like)))
    sel = sel.order_by(SummaryUpload.period_from.desc(), Station.code, SummaryUpload.kind)
    found = db.execute(sel).all()
    names = {u.id: u.full_name for u in db.execute(select(User)).scalars()}
    hist = _history(db, [u for u, _ in found])
    out = []
    for u, st in found:
        gt = (u.data or {}).get("grand_total") or {}
        out.append({
            "id": str(u.id), "station": {"id": str(st.id), "code": st.code, "name": st.name}, "kind": u.kind,
            "kind_label": KIND_LABEL.get(u.kind, u.kind), "agent": _agent(st.code, u.kind), "invoice_no": u.invoice_no,
            "file_name": u.file_name, "invoice_date": (u.data or {}).get("invoice_date") or "",
            "period_from": u.period_from.isoformat(), "period_to": u.period_to.isoformat(), "total": gt.get("total"),
            "uploaded_by": names.get(u.uploaded_by, ""), "uploaded_at": u.uploaded_at.isoformat(),
            "remarks": u.remarks or "", "remarks_by": names.get(u.remarks_by, "") if u.remarks_by else "",
            "remarks_at": u.remarks_at.isoformat() if u.remarks_at else None,
            "verified": u.verified_at is not None, "verified_by": names.get(u.verified_by, "") if u.verified_by else "",
            "verified_at": u.verified_at.isoformat() if u.verified_at else None,
            "history": sorted(hist.get(u.id, []), key=lambda e: e["at"]),
        })
    return out


def _agent(code: str, kind: str) -> str:
    from ..services.station_summary import FORMATS
    return (FORMATS.get((code, kind)) or {}).get("agent", "")


STATUS = Query("verified", pattern="^(verified|not_verified|all)$")
KIND = Query(None, pattern="^(AIRPORT|GROUND_HANDLING)$")


@router.get("")
def verified_invoices(db: Db, station_id: uuid.UUID | None = None, kind: str | None = KIND, month_from: str | None = None,
                      month_to: str | None = None, status: str = STATUS, verified_by: uuid.UUID | None = None,
                      q: str | None = None, user: User = require("admin")):
    rows = _rows(db, station_id, kind, month_from, month_to, status, verified_by, q)
    every = db.execute(select(SummaryUpload.verified_at, SummaryUpload.verified_by)).all()
    stations = db.execute(select(Station).where(Station.id.in_(select(SummaryUpload.station_id))).order_by(Station.code)).scalars()
    verifiers = db.execute(select(User).where(User.id.in_(select(SummaryUpload.verified_by).where(SummaryUpload.verified_by.is_not(None))))
                           .order_by(User.full_name)).scalars()
    return {"rows": rows,
            "counts": {"shown": len(rows), "verified": sum(1 for r in rows if r["verified"]),
                       "not_verified": sum(1 for r in rows if not r["verified"]),
                       "all_uploaded": len(every), "all_verified": sum(1 for v, _ in every if v is not None)},
            "stations": [{"id": str(s.id), "code": s.code} for s in stations],
            "verifiers": [{"id": str(u.id), "name": u.full_name} for u in verifiers]}


@router.get("/register.xlsx")
def export(db: Db, station_id: uuid.UUID | None = None, kind: str | None = KIND, month_from: str | None = None,
           month_to: str | None = None, status: str = STATUS, verified_by: uuid.UUID | None = None, q: str | None = None,
           user: User = require("admin")):
    rows = _rows(db, station_id, kind, month_from, month_to, status, verified_by, q)
    wb = Workbook()
    ws = wb.active
    ws.title = "Verified invoices"
    heads = ["Station", "Service", "Agent", "Invoice no.", "Invoice date", "Period from", "Period to", "Invoice total", "Status",
             "Verified by", "Verified at", "Remarks", "Remarks by", "Uploaded by", "Uploaded at", "File"]
    ws.append(heads)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3864")
    for r in rows:
        ws.append([r["station"]["code"], r["kind_label"], r["agent"], r["invoice_no"], r["invoice_date"], r["period_from"],
                   r["period_to"], float(r["total"]) if r["total"] else None, "Verified" if r["verified"] else "Not verified",
                   r["verified_by"], (r["verified_at"] or "")[:16].replace("T", " "), r["remarks"], r["remarks_by"],
                   r["uploaded_by"], r["uploaded_at"][:16].replace("T", " "), r["file_name"]])
    for col, w in zip("ABCDEFGHIJKLMNOP", (8, 16, 16, 30, 12, 12, 12, 14, 13, 20, 17, 50, 20, 20, 17, 34)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        row[7].number_format = "#,##0.00"
        row[11].alignment = Alignment(wrap_text=True, vertical="top")
    h = wb.create_sheet("History")
    h.append(["Station", "Service", "Invoice no.", "When", "Who", "Event", "Detail"])
    for c in h[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3864")
    for r in rows:
        for e in r["history"]:
            h.append([r["station"]["code"], r["kind_label"], r["invoice_no"], e["at"][:16].replace("T", " "), e["by"], e["event"], e["detail"]])
    for col, w in zip("ABCDEFG", (8, 16, 30, 17, 20, 16, 70)):
        h.column_dimensions[col].width = w
    ws.freeze_panes = h.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="Verified_invoices.xlsx"'})
