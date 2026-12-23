"""Transit check: H9's monthly transit and POB reports imported for a station and checked against its flights."""
import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..deps import Db, audit, ensure_scope, require
from ..models import CaabRecRow, DiscrepancyReview, Station, TaxInvoice, TransitImport, User
from ..services import caab_invoices, caab_reconcile, pdf_tables, tax_reconcile, transit_check
from ..storage import read_upload

router = APIRouter(prefix="/stations/{station_id}/transit-check", tags=["transit"])
KINDS = {"transit": "TRANSIT", "pob": "POB"}


def _station(db: Db, user: User, station_id: uuid.UUID) -> Station:
    ensure_scope(user, station_id)
    station = db.get(Station, station_id)
    if station is None:
        raise HTTPException(404, "Not found")
    if station.code not in transit_check.SPLIT_STATIONS:
        raise HTTPException(404, f"{station.code} has no transit check.")
    return station


async def _read_table(file: UploadFile) -> bytes:
    """An Excel workbook, or a PDF whose tables are read into one: the same readers apply to both."""
    head = await file.read(5)
    await file.seek(0)
    if head.startswith(b"%PDF-") or (file.filename or "").lower().endswith(".pdf"):
        data = await read_upload(file, "pdf")
        try:
            return pdf_tables.workbook_from_pdf(data)
        except pdf_tables.PdfError as e:
            raise HTTPException(422, str(e)) from None
    return await read_upload(file, "xlsx")


def _month(month: str) -> date:
    try:
        y, m = (int(x) for x in month.split("-")[:2])
        return date(y, m, 1)
    except ValueError:
        raise HTTPException(422, "Month must be YYYY-MM") from None


@router.get("/{month}")
def get_check(station_id: uuid.UUID, month: str, db: Db, user: User = require("flight_log.view")):
    station = _station(db, user, station_id)
    return _result(db, station, _month(month))


def _result(db: Db, station: Station, m: date) -> dict:
    return {"station": {"id": str(station.id), "code": station.code}, **tax_reconcile.full_check(db, station, m)}


@router.post("/{month}/import")
async def import_report(station_id: uuid.UUID, month: str, db: Db, kind: str = Query(..., pattern="^(transit|pob|h9)$"),
                        file: UploadFile = File(...), user: User = require("transit.import")):
    station = _station(db, user, station_id)
    m = _month(month)
    data = await _read_table(file)
    if kind == "h9":
        # H9's one DAC detail sheet: the transit by sector and the total POB of each date, kept as both reports.
        try:
            transit, pobs, warnings = transit_check.parse_h9_detail(data, m, station.code)
        except transit_check.ReportError as e:
            raise HTTPException(422, {"message": str(e), "month": e.month.isoformat()[:7] if e.month else None}) from None
        for k, rows in (("TRANSIT", transit), ("POB", pobs)):
            existing = db.execute(select(TransitImport).where(TransitImport.station_id == station.id, TransitImport.month == m,
                                                              TransitImport.kind == k)).scalar_one_or_none()
            if existing is not None:
                db.delete(existing)
                db.flush()
            db.add(TransitImport(station_id=station.id, month=m, kind=k, rows=rows, warnings=warnings[:50] if k == "TRANSIT" else [],
                                 file_name=(file.filename or "")[:200], uploaded_by=user.id))
        db.flush()
        audit(db, user, "transit.imported", "station", station.id, station_id=station.id, month=m.isoformat(), kind="H9 DAC detail",
              rows=len(transit), file=file.filename, warnings=len(warnings))
        return _result(db, station, m)
    parse = transit_check.parse_transit if kind == "transit" else transit_check.parse_pob
    try:
        rows, warnings = parse(data, m, station.code)
    except transit_check.ReportError as e:
        raise HTTPException(422, {"message": str(e), "month": e.month.isoformat()[:7] if e.month else None}) from None
    k = KINDS[kind]
    existing = db.execute(select(TransitImport).where(TransitImport.station_id == station.id, TransitImport.month == m,
                                                      TransitImport.kind == k)).scalar_one_or_none()
    if existing is not None:
        db.delete(existing)
        db.flush()
    db.add(TransitImport(station_id=station.id, month=m, kind=k, rows=rows, warnings=warnings[:50],
                         file_name=(file.filename or "")[:200], uploaded_by=user.id))
    db.flush()
    audit(db, user, "transit.imported", "station", station.id, station_id=station.id, month=m.isoformat(), kind=k, rows=len(rows),
          file=file.filename, warnings=len(warnings))
    return _result(db, station, m)


@router.get("/{month}/invoice-template")
def invoice_template(station_id: uuid.UUID, month: str, db: Db, user: User = require("flight_log.view")):
    station = _station(db, user, station_id)
    m = _month(month)
    return Response(tax_reconcile.template(m), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{station.code}_CAAB_invoice_template_{m:%Y-%m}.xlsx"'})


@router.post("/{month}/invoice")
async def import_invoice(station_id: uuid.UUID, month: str, db: Db, file: UploadFile = File(...),
                         invoice_no: str = Form(""), expect: str = Form(""), user: User = require("transit.import")):
    """A CAAB document for the month: the P7/P8 bill, the OW or FATT sheet (scans are read), or another invoice laid
    out as the template. A month keeps one document of each kind; importing one again replaces it."""
    station = _station(db, user, station_id)
    m = _month(month)
    head = await file.read(5)
    await file.seek(0)
    is_pdf = head.startswith(b"%PDF-") or (file.filename or "").lower().endswith(".pdf")
    doc = None
    if is_pdf:
        raw = await read_upload(file, "pdf")
        try:
            doc = await run_in_threadpool(caab_invoices.read, raw, file.filename or "")
        except caab_invoices.ReadError as e:
            raise HTTPException(422, {"message": str(e), "month": e.month.strftime("%Y-%m") if e.month else None}) from None
        await file.seek(0)
    if expect and expect in caab_invoices.KIND_LABEL and (doc is None or doc["kind"] != expect):
        # Imported in one document's box: it must be that document.
        found = f"CAAB's {caab_invoices.KIND_LABEL[doc['kind']]}" if doc is not None else "not a CAAB document the system knows"
        raise HTTPException(422, f"{file.filename or 'This file'} is {found}, not the {caab_invoices.KIND_LABEL[expect]}. "
                                 "Import it in its own box.")
    if doc is not None:
        kind, details, warnings, number = doc["kind"], doc["details"], doc["warnings"], doc["invoice_no"]
        doc_month = doc["month"] or m
        if doc_month != m:
            raise HTTPException(422, {"message": f"This {caab_invoices.KIND_LABEL[kind]} is for {doc_month:%B %Y}, and this page "
                                                 f"shows {m:%B %Y}.", "month": doc_month.strftime("%Y-%m")})
        rows = caab_invoices.lines_for(kind, details, m)
    else:
        data = await _read_table(file)
        try:
            number, rows, warnings = tax_reconcile.parse_invoice(data, m)
        except tax_reconcile.InvoiceError as e:
            raise HTTPException(422, str(e)) from None
        kind, details = "OTHER", {}
    number = (invoice_no.strip() or number)[:60]
    existing = _doc(db, station, m, kind)
    if existing is not None:
        db.delete(existing)
        db.flush()
    db.add(TaxInvoice(station_id=station.id, month=m, kind=kind, details=details, invoice_no=number, rows=rows,
                      warnings=warnings[:50], file_name=(file.filename or "")[:200], uploaded_by=user.id))
    db.flush()
    audit(db, user, "tax_invoice.imported", "station", station.id, station_id=station.id, month=m.isoformat(), kind=kind,
          invoice_no=number, rows=len(rows), file=file.filename, replaced=existing is not None, warnings=len(warnings),
          to_check=sum(1 for r in rows if r.get("check")))
    return _result(db, station, m)


def _doc(db: Db, station: Station, m: date, kind: str) -> TaxInvoice | None:
    return db.execute(select(TaxInvoice).where(TaxInvoice.station_id == station.id, TaxInvoice.month == m,
                                               TaxInvoice.kind == kind)).scalar_one_or_none()


class DetailsIn(BaseModel):
    details: dict
    note: str = Field("", max_length=500)


@router.put("/{month}/invoice/{kind}")
def correct_invoice(station_id: uuid.UUID, month: str, kind: str, body: DetailsIn, db: Db, user: User = require("transit.import")):
    """Correct what was read from a document (a day on a scanned sheet, a flight on the P7/P8 bill): its lines and
    checks are worked out again. The audit trail keeps what was there before."""
    station = _station(db, user, station_id)
    m = _month(month)
    doc = _doc(db, station, m, kind)
    if doc is None or kind == "OTHER":
        raise HTTPException(404, "No such document is imported for this month.")
    try:
        details = _clean_details(kind, body.details)
    except (KeyError, TypeError, ValueError):
        raise HTTPException(422, "The corrected lines could not be read: numbers are needed in every box.") from None
    before = doc.details
    doc.details = details
    doc.rows = caab_invoices.lines_for(kind, details, m)
    doc.warnings = caab_invoices.recheck(kind, details)[:50]
    db.flush()
    changed = _changes(kind, before, details)
    audit(db, user, "tax_invoice.corrected", "station", station.id, station_id=station.id, month=m.isoformat(), kind=kind,
          invoice_no=doc.invoice_no, changes=changed[:200], note=body.note)
    return _result(db, station, m)


def _clean_details(kind: str, d: dict) -> dict:
    if kind == "EMB":
        flights = []
        for f in d["flights"]:
            row = {"date": date.fromisoformat(f["date"]).isoformat(), "flight": str(f["flight"]).strip().upper()[:12]}
            for k in ("pax", "infant", "transit", "others", "fee"):
                row[k] = int(f[k])
                if row[k] < 0:
                    raise ValueError
            row["amount"] = f"{float(f['amount']):.2f}"
            flights.append(row)
        return {**d, "flights": flights, "vat": f"{float(d['vat']):.2f}"}
    if kind == "P7P8":
        flights = []
        for f in d["flights"]:
            row = {"date": date.fromisoformat(f["date"]).isoformat(), "flight": str(f["flight"]).strip().upper()[:12]}
            for k in ("pax_saarc", "pax_outside", "infant_saarc", "infant_outside", "transit_saarc", "transit_outside",
                      "others_saarc", "others_outside", "fee_saarc", "fee_outside"):
                row[k] = int(f[k])
                if row[k] < 0:
                    raise ValueError
            row["amount"] = f"{float(f['amount']):.2f}"
            flights.append(row)
        return {**d, "flights": flights}
    rows = []
    for r in d["day_rows"]:
        row = {"day": int(r["day"]), "flight": str(r.get("flight", "")).strip().upper()[:12]}
        for k in ("total", "transit", "chd", "ar1", "ar2", "ar3", "pax"):
            row[k] = int(r.get(k) or 0)
            if row[k] < 0:
                raise ValueError
        rows.append(row)                                     # corrected by a person: no longer flagged
    return {**d, "day_rows": rows, "rates": [int(x) for x in d.get("rates") or []][:3]}


def _changes(kind: str, before: dict, after: dict) -> list[str]:
    key, items = ("flights", lambda r: f"{r['flight']} {r['date']}") if kind in ("P7P8", "EMB") else ("day_rows", lambda r: f"day {r['day']}")
    old = {items(r): r for r in before.get(key, [])}
    out = []
    for r in after.get(key, []):
        o = old.get(items(r), {})
        diff = [f"{k} {o.get(k)} -> {v}" for k, v in r.items() if k != "check" and o.get(k) != v]
        if diff:
            out.append(f"{items(r)}: " + ", ".join(diff))
    return out


@router.delete("/{month}/invoice/{kind}")
def remove_invoice(station_id: uuid.UUID, month: str, kind: str, db: Db, user: User = require("transit.import")):
    station = _station(db, user, station_id)
    m = _month(month)
    existing = _doc(db, station, m, kind)
    if existing is None:
        raise HTTPException(404, "No such document is imported for this month.")
    audit(db, user, "tax_invoice.removed", "station", station.id, station_id=station.id, month=m.isoformat(), kind=kind,
          invoice_no=existing.invoice_no, file=existing.file_name)
    db.delete(existing)
    db.flush()
    return _result(db, station, m)


@router.delete("/{month}/imports")
def clear_imports(station_id: uuid.UUID, month: str, db: Db, kind: str = Query("all", pattern="^(transit|pob|h9|all)$"),
                  user: User = require("transit.import")):
    """Remove a month's imported H9 report (transit or pob), or clear the month: both H9 reports, the CAAB invoice and
    the discrepancy statuses. The audit trail keeps what was removed."""
    station = _station(db, user, station_id)
    m = _month(month)
    kinds = ["TRANSIT", "POB"] if kind in ("all", "h9") else [KINDS[kind]]
    removed = []
    for imp in db.execute(select(TransitImport).where(TransitImport.station_id == station.id, TransitImport.month == m,
                                                      TransitImport.kind.in_(kinds))).scalars().all():
        removed.append(f"{imp.kind}: {imp.file_name}")
        db.delete(imp)
    reviews = 0
    if kind == "all":
        for inv in db.execute(select(TaxInvoice).where(TaxInvoice.station_id == station.id, TaxInvoice.month == m)).scalars().all():
            removed.append(f"INVOICE {inv.kind}: {inv.file_name}")
            db.delete(inv)
        for r in db.execute(select(DiscrepancyReview).where(DiscrepancyReview.station_id == station.id,
                                                            DiscrepancyReview.month == m)).scalars().all():
            reviews += 1
            db.delete(r)
    if not removed and not reviews:
        raise HTTPException(404, "Nothing is imported for this month.")
    db.flush()
    audit(db, user, "transit.cleared", "station", station.id, station_id=station.id, month=m.isoformat(), kind=kind,
          removed=removed, statuses_cleared=reviews)
    return _result(db, station, m)


class ReviewIn(BaseModel):
    key: str = Field(min_length=1, max_length=160)
    status: str = Field(pattern="^(OPEN|INVESTIGATING|RESOLVED|ACCEPTED|DELETED)$")
    note: str = Field("", max_length=500)


class BulkReviewIn(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=2000)
    status: str = Field(pattern="^(OPEN|INVESTIGATING|RESOLVED|ACCEPTED|DELETED)$")
    note: str = Field("", max_length=500)


def _review(db: Db, user: User, station: Station, m: date, x: dict, status: str, note: str) -> bool:
    """Set one discrepancy's status (and note), with the change in the audit trail. False when nothing changed."""
    r = db.execute(select(DiscrepancyReview).where(DiscrepancyReview.station_id == station.id, DiscrepancyReview.month == m,
                                                   DiscrepancyReview.key == x["key"])).scalar_one_or_none()
    before = (r.status, r.note) if r else ("OPEN", "")
    if before == (status, note):
        return False
    if r is None:
        r = DiscrepancyReview(station_id=station.id, month=m, key=x["key"], updated_by=user.id)
        db.add(r)
    r.status, r.note, r.updated_by = status, note, user.id
    r.updated_at = datetime.now(timezone.utc)
    db.flush()
    audit(db, user, "discrepancy.status", "discrepancy", r.id, station_id=station.id, month=m.isoformat(), key=x["key"],
          flight=x["flight"], date=x["date"], message=x["message"], **{"from": before[0]}, to=status, note=note)
    return True


@router.put("/{month}/review")
def set_review(station_id: uuid.UUID, month: str, body: ReviewIn, db: Db, user: User = require("transit.import")):
    """Where a discrepancy stands. Resolving or accepting one needs a note saying why."""
    station = _station(db, user, station_id)
    m = _month(month)
    current = {x["key"]: x for x in tax_reconcile.full_check(db, station, m)["issues"]}
    if body.key not in current:
        raise HTTPException(404, "This discrepancy is no longer found by the check.")
    note = body.note.strip()
    if body.status in ("RESOLVED", "ACCEPTED") and not note:
        raise HTTPException(422, "Say how it was resolved, or why the difference is accepted.")
    _review(db, user, station, m, current[body.key], body.status, note)
    return _result(db, station, m)


@router.put("/{month}/review/bulk")
def set_reviews(station_id: uuid.UUID, month: str, body: BulkReviewIn, db: Db, user: User = require("transit.import")):
    """Several discrepancies at once, e.g. "Clear all": every listed one deleted (each can be put back)."""
    station = _station(db, user, station_id)
    m = _month(month)
    current = {x["key"]: x for x in tax_reconcile.full_check(db, station, m)["issues"]}
    note = body.note.strip()
    if body.status in ("RESOLVED", "ACCEPTED") and not note:
        raise HTTPException(422, "Say how they were resolved, or why the differences are accepted.")
    for k in dict.fromkeys(body.keys):
        if k in current:
            _review(db, user, station, m, current[k], body.status, note)
    return _result(db, station, m)


@router.get("/{month}/history")
def get_history(station_id: uuid.UUID, month: str, db: Db, key: str | None = None, user: User = require("flight_log.view")):
    station = _station(db, user, station_id)
    return tax_reconcile.history(db, station, _month(month), key)


@router.get("/{month}/report.xlsx")
def report(station_id: uuid.UUID, month: str, db: Db, user: User = require("flight_log.view")):
    station = _station(db, user, station_id)
    m = _month(month)
    data = tax_reconcile.report_xlsx(station, m, tax_reconcile.full_check(db, station, m))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{station.code}_CAAB_reconciliation_{m:%Y-%m}.xlsx"'})


# ------------------------------------------------------------------------------- the CAAB passenger reconciliation

class RecSystemIn(BaseModel):
    pob: int | None = Field(None, ge=0, le=1000)
    non_saarc: int | None = Field(None, ge=0, le=1000)
    saarc: int | None = Field(None, ge=0, le=1000)


class RecManualIn(BaseModel):
    """H9's and CAAB's figures entered by hand (each None = not entered)."""
    h9_pob: int | None = Field(None, ge=0, le=1000)
    h9_non_saarc: int | None = Field(None, ge=0, le=1000)
    caab_total: int | None = Field(None, ge=0, le=1000)
    caab_area1: int | None = Field(None, ge=0, le=1000)
    caab_area2: int | None = Field(None, ge=0, le=1000)
    billed_ow: str | None = Field(None, max_length=20)
    billed_fatt: str | None = Field(None, max_length=20)
    billed_bd: str | None = Field(None, max_length=20)
    billed_p7p8: str | None = Field(None, max_length=20)


class RecRowIn(BaseModel):
    system: RecSystemIn | None = None
    manual: RecManualIn | None = None
    reset_system: bool = False
    remarks: str | None = Field(None, max_length=500)
    verify: bool | None = None


@router.get("/{month}/caab-reconciliation")
def get_caab_rec(station_id: uuid.UUID, month: str, db: Db, user: User = require("flight_log.view")):
    station = _station(db, user, station_id)
    return caab_reconcile.build(db, station, _month(month))


@router.put("/{month}/caab-reconciliation/{day}")
def set_caab_rec(station_id: uuid.UUID, month: str, day: date, body: RecRowIn, db: Db, user: User = require("caab_rec.edit")):
    """One date: the system's figures changed for the reconciliation (or back to the flight log's), its remarks, and
    its verification. A date that is not Matched is verified only with a remark."""
    station = _station(db, user, station_id)
    m = _month(month)
    data = body.model_dump()
    if data["system"] is not None:
        data["system"] = {k: v for k, v in data["system"].items() if v is not None}
    try:
        changes = caab_reconcile.update(db, user, station, m, day, data)
    except caab_reconcile.RecError as e:
        db.rollback()
        raise HTTPException(422, str(e)) from None
    if changes:
        rec = db.execute(select(CaabRecRow).where(CaabRecRow.station_id == station.id, CaabRecRow.day == day)).scalar_one()
        audit(db, user, "caab_rec.changed", "caab_rec_row", rec.id, station_id=station.id, month=m.isoformat(),
              date=day.isoformat(), changes=changes)
    db.commit()
    return caab_reconcile.build(db, station, m)


@router.post("/{month}/caab-reconciliation/verify-matched")
def verify_matched(station_id: uuid.UUID, month: str, db: Db, user: User = require("caab_rec.edit")):
    station = _station(db, user, station_id)
    m = _month(month)
    n = caab_reconcile.verify_matched(db, user, station, m)
    if n:
        audit(db, user, "caab_rec.verified", "station", station.id, station_id=station.id, month=m.isoformat(), dates=n)
    db.commit()
    return caab_reconcile.build(db, station, m)


@router.get("/{month}/caab-reconciliation.xlsx")
def caab_rec_xlsx(station_id: uuid.UUID, month: str, db: Db, user: User = require("flight_log.view")):
    station = _station(db, user, station_id)
    m = _month(month)
    data = caab_reconcile.xlsx(caab_reconcile.build(db, station, m))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{station.code}_CAAB_passenger_reconciliation_{m:%Y-%m}.xlsx"'})
