"""Disputes and credit notes (administrators, the verification staff): a line of an uploaded invoice disputed with
the agent, followed until the agent credits it, rejects it, or the dispute is withdrawn."""
import io
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from ..deps import Db, audit, require
from ..models import DiscrepancyRecord, InvoiceDispute, Station, SummaryUpload, User
from ..services.controls import currency_of
from ..services.discrepancy_sync import record_for_dispute, sync_record
from ..services.station_summary import KIND_LABEL

router = APIRouter(prefix="/disputes", tags=["disputes"])
STATUSES = ("OPEN", "RAISED", "ACCEPTED", "CREDITED", "REJECTED", "WITHDRAWN")
STATUS_LABEL = {"OPEN": "Open", "RAISED": "Raised with the agent", "ACCEPTED": "Accepted, credit expected",
                "CREDITED": "Credited", "REJECTED": "Rejected by the agent", "WITHDRAWN": "Withdrawn"}
ACTIVE = ("OPEN", "RAISED", "ACCEPTED")


def as_dict(d: InvoiceDispute, names: dict, station: Station | None = None) -> dict:
    return {"id": str(d.id), "upload_id": str(d.upload_id), "station": {"id": str(d.station_id), "code": station.code if station else ""},
            "kind": d.kind, "kind_label": KIND_LABEL.get(d.kind, d.kind), "invoice_no": d.invoice_no, "line": d.line,
            "currency": d.currency, "amount": f"{d.amount:.2f}", "reason": d.reason, "status": d.status,
            "status_label": STATUS_LABEL[d.status], "raised_on": d.raised_on.isoformat() if d.raised_on else None,
            "agent_reply": d.agent_reply, "credit_note_no": d.credit_note_no,
            "credit_amount": f"{d.credit_amount:.2f}" if d.credit_amount is not None else None,
            "credit_date": d.credit_date.isoformat() if d.credit_date else None,
            "record_id": str(d.record_id) if d.record_id else None,
            "created_by": names.get(d.created_by, ""), "created_at": d.created_at.isoformat(),
            "updated_by": names.get(d.updated_by, "") if d.updated_by else "",
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
            "age_days": (date.today() - (d.raised_on or d.created_at.date())).days if d.status in ACTIVE else None}


def _names(db: Db) -> dict:
    return {u.id: u.full_name for u in db.execute(select(User)).scalars()}


class DisputeIn(BaseModel):
    upload_id: uuid.UUID
    line: str = Field(min_length=1, max_length=200)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    reason: str = Field("", max_length=4000)


class DisputeUpdate(BaseModel):
    status: str = Field(pattern="^(OPEN|RAISED|ACCEPTED|CREDITED|REJECTED|WITHDRAWN)$")
    amount: Decimal | None = Field(None, gt=0, max_digits=14, decimal_places=2)
    reason: str | None = Field(None, max_length=4000)
    raised_on: date | None = None
    agent_reply: str | None = Field(None, max_length=4000)
    credit_note_no: str | None = Field(None, max_length=60)
    credit_amount: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)
    credit_date: date | None = None


@router.post("", status_code=201)
def create(body: DisputeIn, db: Db, user: User = require("admin")):
    up = db.get(SummaryUpload, body.upload_id)
    if up is None:
        raise HTTPException(404, "That invoice is not uploaded.")
    d = InvoiceDispute(upload_id=up.id, station_id=up.station_id, kind=up.kind, invoice_no=up.invoice_no or up.file_name[:60],
                       line=body.line.strip(), currency=currency_of(db, up.station_id, up.kind), amount=body.amount,
                       reason=body.reason.strip(), created_by=user.id)
    db.add(d)
    db.flush()
    audit(db, user, "dispute.created", "station", up.station_id, station_id=up.station_id, dispute_id=str(d.id),
          upload_id=str(up.id), invoice_no=d.invoice_no, line=d.line, amount=str(d.amount))
    return as_dict(d, _names(db), db.get(Station, up.station_id))


@router.put("/{dispute_id}")
def update(dispute_id: uuid.UUID, body: DisputeUpdate, db: Db, user: User = require("admin")):
    d = db.get(InvoiceDispute, dispute_id)
    if d is None:
        raise HTTPException(404, "Dispute not found.")
    before = as_dict(d, {})
    if body.status == "CREDITED":
        if not (body.credit_note_no or d.credit_note_no).strip() or (body.credit_amount if body.credit_amount is not None else d.credit_amount) is None:
            raise HTTPException(422, "A credited dispute needs the agent's credit note number and amount.")
    for k in ("amount", "raised_on", "credit_amount", "credit_date"):
        v = getattr(body, k)
        if v is not None:
            setattr(d, k, v)
    for k in ("reason", "agent_reply", "credit_note_no"):
        v = getattr(body, k)
        if v is not None:
            setattr(d, k, v.strip())
    if body.status == "RAISED" and d.raised_on is None:
        d.raised_on = date.today()
    if body.status == "CREDITED" and d.credit_date is None:
        d.credit_date = date.today()
    d.status = body.status
    d.updated_by, d.updated_at = user.id, datetime.now(timezone.utc)
    db.flush()
    # the discrepancy record follows: a row for a dispute raised on its own, and the row brought up to date
    if d.record_id:
        rec = db.get(DiscrepancyRecord, d.record_id)
        if rec is not None:
            sync_record(db, rec)
            rec.updated_by = user.id
    elif d.status in ("RAISED", "ACCEPTED", "CREDITED", "REJECTED"):
        record_for_dispute(db, d, user.id)
    db.flush()
    after = as_dict(d, {})
    audit(db, user, "dispute.updated", "station", d.station_id, station_id=d.station_id, dispute_id=str(d.id),
          invoice_no=d.invoice_no, line=d.line, before={k: before[k] for k in ("status", "amount", "credit_note_no", "credit_amount")},
          after={k: after[k] for k in ("status", "amount", "credit_note_no", "credit_amount")})
    return as_dict(d, _names(db), db.get(Station, d.station_id))


def _rows(db: Db, station_id, kind, status, q, month_from, month_to) -> list[dict]:
    sel = select(InvoiceDispute, Station).join(Station, Station.id == InvoiceDispute.station_id)
    if station_id:
        sel = sel.where(InvoiceDispute.station_id == station_id)
    if kind:
        sel = sel.where(InvoiceDispute.kind == kind)
    if status == "active":
        sel = sel.where(InvoiceDispute.status.in_(ACTIVE))
    elif status:
        sel = sel.where(InvoiceDispute.status == status)
    if q and q.strip():
        like = f"%{q.strip()}%"
        sel = sel.where(or_(InvoiceDispute.invoice_no.ilike(like), InvoiceDispute.line.ilike(like), InvoiceDispute.reason.ilike(like),
                            InvoiceDispute.credit_note_no.ilike(like)))
    if month_from:
        sel = sel.where(InvoiceDispute.created_at >= datetime.fromisoformat(month_from + "-01T00:00:00+00:00"))
    if month_to:
        y, m = (int(x) for x in month_to.split("-"))
        sel = sel.where(InvoiceDispute.created_at < datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc))
    names = _names(db)
    return [as_dict(d, names, st) for d, st in db.execute(sel.order_by(InvoiceDispute.created_at.desc())).all()]


def totals(rows: list[dict]) -> list[dict]:
    """Per currency: disputed, still open, credited (recovered)."""
    out: dict[str, dict] = {}
    for r in rows:
        t = out.setdefault(r["currency"] or "?", {"currency": r["currency"] or "?", "disputed": Decimal(0), "open": Decimal(0),
                                                  "recovered": Decimal(0), "count": 0, "open_count": 0})
        if r["status"] == "WITHDRAWN":
            continue
        t["count"] += 1
        t["disputed"] += Decimal(r["amount"])
        if r["status"] in ACTIVE:
            t["open"] += Decimal(r["amount"])
            t["open_count"] += 1
        if r["status"] == "CREDITED":
            t["recovered"] += Decimal(r["credit_amount"] or "0")
    return [{**v, **{k: f"{v[k]:.2f}" for k in ("disputed", "open", "recovered")}} for v in sorted(out.values(), key=lambda v: v["currency"])]


MONTH = Query(None, pattern=r"^\d{4}-\d{2}$")


@router.get("")
def register(db: Db, station_id: uuid.UUID | None = None, kind: str | None = Query(None, pattern="^(AIRPORT|GROUND_HANDLING)$"),
             status: str | None = Query(None, pattern="^(active|OPEN|RAISED|ACCEPTED|CREDITED|REJECTED|WITHDRAWN)$"),
             q: str | None = None, month_from: str | None = MONTH, month_to: str | None = MONTH, user: User = require("admin")):
    rows = _rows(db, station_id, kind, status, q, month_from, month_to)
    stations = db.execute(select(Station).where(Station.id.in_(select(InvoiceDispute.station_id))).order_by(Station.code)).scalars()
    return {"rows": rows, "totals": totals(rows), "stations": [{"id": str(s.id), "code": s.code} for s in stations],
            "statuses": [{"value": k, "label": v} for k, v in STATUS_LABEL.items()]}


@router.get("/register.xlsx")
def export(db: Db, station_id: uuid.UUID | None = None, kind: str | None = Query(None, pattern="^(AIRPORT|GROUND_HANDLING)$"),
           status: str | None = Query(None, pattern="^(active|OPEN|RAISED|ACCEPTED|CREDITED|REJECTED|WITHDRAWN)$"),
           q: str | None = None, month_from: str | None = MONTH, month_to: str | None = MONTH, user: User = require("admin")):
    rows = _rows(db, station_id, kind, status, q, month_from, month_to)
    wb = Workbook()
    ws = wb.active
    ws.title = "Disputes"
    ws.append(["Station", "Service", "Invoice no.", "Line", "Currency", "Disputed", "Reason", "Status", "Raised on", "Agent's reply",
               "Credit note", "Credited", "Credit date", "Opened by", "Opened at", "Days open"])
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3864")
    for r in rows:
        ws.append([r["station"]["code"], r["kind_label"], r["invoice_no"], r["line"], r["currency"], float(r["amount"]), r["reason"],
                   r["status_label"], r["raised_on"], r["agent_reply"], r["credit_note_no"],
                   float(r["credit_amount"]) if r["credit_amount"] else None, r["credit_date"], r["created_by"],
                   r["created_at"][:16].replace("T", " "), r["age_days"]])
    for col, w in zip("ABCDEFGHIJKLMNOP", (8, 16, 26, 40, 9, 13, 40, 22, 11, 40, 18, 13, 11, 18, 17, 9)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="Invoice_disputes.xlsx"'})
