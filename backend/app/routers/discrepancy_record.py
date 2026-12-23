"""Discrepancy record and its dashboard: administrators only (the admin team)."""
import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..deps import Db, audit, require
from ..models import DiscrepancyRecord, FxRate, User
from ..services import discrepancy_record as dr
from ..storage import read_upload

router = APIRouter(prefix="/discrepancy-record", tags=["discrepancy record"])


def _records(db: Db, year: int | None = None) -> list[DiscrepancyRecord]:
    q = select(DiscrepancyRecord).order_by(DiscrepancyRecord.date_raised.desc(), DiscrepancyRecord.created_at.desc())
    if year:
        q = q.where(DiscrepancyRecord.date_raised >= date(year, 1, 1), DiscrepancyRecord.date_raised <= date(year, 12, 31))
    return list(db.execute(q).scalars())


def _result(db: Db, year: int | None) -> dict:
    every = _records(db)
    shown = [r for r in every if not year or r.date_raised.year == year]
    fx = db.execute(select(FxRate).order_by(FxRate.currency)).scalars().all()
    return {"year": year, "records": [dr.as_dict(r) for r in shown], "dashboard": dr.dashboard(db, every),
            "year_dashboard": dr.dashboard(db, shown) if year else None,
            "years": sorted({r.date_raised.year for r in every}, reverse=True),
            "rates": [{"currency": r.currency, "per_usd": f"{Decimal(r.per_usd).normalize():f}", "source": r.source,
                       "updated_at": r.updated_at.isoformat()} for r in fx],
            "outcomes": dr.OUTCOMES, "parties": sorted({r.raised_to for r in every}),
            "currencies": sorted({r.currency for r in fx} | {r.currency for r in every if r.currency})}


@router.get("")
def get_record(db: Db, year: int | None = Query(None, ge=2000, le=2100), user: User = require("admin")):
    return _result(db, year)


class RecordIn(BaseModel):
    date_raised: date
    raised_to: str = Field(min_length=1, max_length=80)
    station_code: str = Field("", max_length=3)
    discrepancy: str = Field(min_length=1, max_length=4000)
    action_taken: str = Field("", max_length=300)
    status: str = Field(pattern="^(PENDING|DONE)$")
    outcome: str = Field(pattern="^(" + "|".join(dr.OUTCOMES) + ")$")
    currency: str = Field("", max_length=3)
    expected_amount: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)
    recovered_amount: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)
    credit_note: str = Field("", max_length=4000)


def _apply(r: DiscrepancyRecord, body: RecordIn) -> None:
    r.date_raised = body.date_raised
    r.raised_to = body.raised_to.strip()
    r.station_code = (body.station_code.strip().upper() or dr.station_for(body.raised_to))[:3]
    r.discrepancy = body.discrepancy.strip()
    r.action_taken = body.action_taken.strip()
    r.status = body.status
    r.outcome = body.outcome
    r.currency = body.currency.strip().upper()
    r.expected_amount = body.expected_amount
    r.expected_text = f"{r.currency} {body.expected_amount:,.2f}" if body.expected_amount is not None else ""
    r.recovered_amount = body.recovered_amount if body.outcome in dr.RECOVERED else None
    r.credit_note = body.credit_note.strip()


def _check(body: RecordIn) -> None:
    if body.expected_amount is not None and not body.currency.strip():
        raise HTTPException(422, "Choose the currency of the expected amount.")
    if body.recovered_amount is not None and body.expected_amount is not None and body.recovered_amount > body.expected_amount:
        raise HTTPException(422, "The amount recovered is more than the amount expected.")


@router.post("")
def add(body: RecordIn, db: Db, year: int | None = Query(None), user: User = require("admin")):
    _check(body)
    r = DiscrepancyRecord(created_by=user.id, updated_by=user.id)
    _apply(r, body)
    db.add(r)
    db.flush()
    audit(db, user, "discrepancy_record.added", "discrepancy_record", r.id, raised_to=r.raised_to, date=r.date_raised.isoformat(),
          amount=r.expected_text)
    return _result(db, year)


class RateIn(BaseModel):
    currency: str = Field(pattern="^[A-Z]{3}$")
    per_usd: Decimal = Field(gt=0, max_digits=14, decimal_places=6)
    source: str = Field("", max_length=200)


@router.put("/rates")
def set_rate(body: RateIn, db: Db, year: int | None = Query(None), user: User = require("admin")):
    """How many of a currency make one US dollar, for the dashboard's USD totals."""
    r = db.get(FxRate, body.currency)
    before = f"{r.per_usd}" if r else None
    if r is None:
        r = FxRate(currency=body.currency, per_usd=body.per_usd)
        db.add(r)
    from datetime import datetime, timezone
    r.per_usd, r.source, r.updated_by, r.updated_at = body.per_usd, body.source.strip(), user.id, datetime.now(timezone.utc)
    if body.currency == "USD" and body.per_usd != 1:
        raise HTTPException(422, "USD is the base: 1 USD = 1 USD.")
    db.flush()
    audit(db, user, "fx_rate.set", "fx_rate", None, currency=body.currency, before=before, after=f"{body.per_usd}", source=body.source)
    return _result(db, year)


@router.put("/{record_id}")
def edit(record_id: uuid.UUID, body: RecordIn, db: Db, year: int | None = Query(None), user: User = require("admin")):
    _check(body)
    r = db.get(DiscrepancyRecord, record_id)
    if r is None:
        raise HTTPException(404, "Not found")
    before = dr.as_dict(r)
    _apply(r, body)
    r.updated_by = user.id
    from datetime import datetime, timezone
    r.updated_at = datetime.now(timezone.utc)
    db.flush()
    after = dr.as_dict(r)
    changes = {k: [before[k], after[k]] for k in after if k not in ("updated_at", "outcome_label") and before[k] != after[k]}
    audit(db, user, "discrepancy_record.edited", "discrepancy_record", r.id, changes=changes)
    return _result(db, year)


@router.delete("/{record_id}")
def remove(record_id: uuid.UUID, db: Db, year: int | None = Query(None), user: User = require("admin")):
    r = db.get(DiscrepancyRecord, record_id)
    if r is None:
        raise HTTPException(404, "Not found")
    audit(db, user, "discrepancy_record.deleted", "discrepancy_record", r.id, record=dr.as_dict(r))
    db.delete(r)
    db.flush()
    return _result(db, year)


@router.post("/import")
async def import_excel(db: Db, file: UploadFile = File(...), replace: bool = Query(False), year: int | None = Query(None),
                       user: User = require("admin")):
    """The team's Excel sheet. Rows already in the record (same date, party and discrepancy) are not added twice."""
    data = await read_upload(file, "xlsx")
    try:
        rows, warnings = dr.read_excel(data)
    except dr.RecordError as e:
        raise HTTPException(422, str(e)) from None
    existing = {(r.date_raised, r.raised_to.upper(), r.discrepancy.strip().lower()) for r in _records(db)}
    added = 0
    for row in rows:
        key = (row["date_raised"], row["raised_to"].upper(), row["discrepancy"].strip().lower())
        if key in existing:
            continue
        existing.add(key)
        db.add(DiscrepancyRecord(**row, created_by=user.id, updated_by=user.id))
        added += 1
    db.flush()
    audit(db, user, "discrepancy_record.imported", "discrepancy_record", None, file=file.filename, rows=len(rows), added=added,
          warnings=len(warnings))
    out = _result(db, year)
    out["imported"] = {"rows": len(rows), "added": added, "skipped": len(rows) - added, "warnings": warnings}
    return out


@router.get("/record.xlsx")
def export(db: Db, year: int | None = Query(None), user: User = require("admin")):
    records = _records(db, year)
    every = _records(db)
    dash = dr.dashboard(db, records if year else every)
    name = f"Discrepancy_record_{year}.xlsx" if year else "Discrepancy_record.xlsx"
    return Response(dr.xlsx(records, dash, dr.rates(db)), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
