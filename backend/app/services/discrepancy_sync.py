"""Discrepancies raised from the uploaded invoices, kept in the discrepancy record (the admin team's sheet).

Raising a discrepancy on an invoice opens a dispute on each line chosen and one row of the record for them all. The
row then follows its disputes: the amount expected, what the agent credited (credit notes), and the outcome.
A dispute raised on its own (from a line of the reconciliation) gets a row of its own when it is raised.
"""
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DiscrepancyRecord, InvoiceDispute, Station, SummaryUpload
from . import station_summary as ss

# The agent as the record names it (the team's sheet uses these short names)
PARTY = {"Dammam Airports": "DACO", "Pos Aviation": "POS", "Malaysia Airports": "KLIA", "dnata": "DNATA",
         "Dubai Airports": "Dubai Airports", "Biman": "BIMAN", "MATAR": "MATAR", "QAS": "QAS", "SGS": "SGS", "NAC": "NAC"}


def party_for(code: str, kind: str) -> str:
    agent = (ss.FORMATS.get((code, kind)) or {}).get("agent") or ""
    return PARTY.get(agent, agent) or ss.KIND_LABEL.get(kind, kind)


def describe(up: SummaryUpload, station: Station, lines: list[tuple[str, Decimal]], currency: str) -> str:
    head = f"{station.code} invoice {up.invoice_no or up.file_name} ({up.period_from:%d %b} to {up.period_to:%d %b %Y})"
    body = "; ".join(f"{line}: {currency} {amount:,.2f}" for line, amount in lines)
    return f"{head}: {body}"[:4000]


def sync_record(db: Session, record: DiscrepancyRecord) -> None:
    """The row follows its disputes: expected, recovered, credit notes, outcome and status."""
    ds = [d for d in db.execute(select(InvoiceDispute).where(InvoiceDispute.record_id == record.id)).scalars()
          if d.status != "WITHDRAWN"]
    if not ds:
        record.outcome, record.status = "CLOSED", "DONE"
        record.updated_at = datetime.now(timezone.utc)
        return
    expected = sum((d.amount for d in ds), Decimal(0))
    credited = [d for d in ds if d.status == "CREDITED"]
    recovered = sum((d.credit_amount or Decimal(0) for d in credited), Decimal(0))
    open_ = [d for d in ds if d.status in ("OPEN", "RAISED")]
    accepted = [d for d in ds if d.status == "ACCEPTED"]
    rejected = [d for d in ds if d.status == "REJECTED"]
    if open_:
        outcome = "PARTLY" if recovered else "OPEN"
    elif accepted:
        outcome = "AGREED"
    elif len(rejected) == len(ds):
        outcome = "REJECTED"
    elif recovered >= expected:
        outcome = "CREDIT_RECEIVED"
    elif recovered:
        outcome = "PARTLY"
    else:
        outcome = "CLOSED"
    record.expected_amount = expected
    record.expected_text = f"{record.currency} {expected:,.2f}"
    record.outcome = outcome
    record.recovered_amount = recovered if outcome in ("CREDIT_RECEIVED", "PARTLY", "SETTLED") else None
    record.status = "PENDING" if open_ or accepted else "DONE"
    notes = [f"{d.credit_note_no} ({d.currency} {d.credit_amount:,.2f}, {d.line})" for d in credited if d.credit_note_no]
    notes += [f"Rejected: {d.line}" + (f" ({d.agent_reply})" if d.agent_reply else "") for d in rejected]
    record.credit_note = "; ".join(notes)[:4000]
    record.updated_at = datetime.now(timezone.utc)


def record_for_dispute(db: Session, d: InvoiceDispute, user_id) -> DiscrepancyRecord:
    """A dispute raised on its own gets a row of the record."""
    up = db.get(SummaryUpload, d.upload_id)
    st = db.get(Station, d.station_id)
    r = DiscrepancyRecord(date_raised=d.raised_on or date.today(), raised_to=party_for(st.code, d.kind), station_code=st.code[:3],
                          discrepancy=describe(up, st, [(d.line, d.amount)], d.currency) + (f". {d.reason}" if d.reason else ""),
                          action_taken="Raised with the agent", status="PENDING", outcome="OPEN", currency=d.currency,
                          upload_id=up.id if up else None, created_by=user_id, updated_by=user_id)
    db.add(r)
    db.flush()
    d.record_id = r.id
    sync_record(db, r)
    return r
