"""Demo data inside a real installation: load it to try the system, then remove it exactly.

What is demo: stations, vendors, service types, tolerances and people marked is_demo, and every
record that belongs to them (contracts, rates, flight logs, invoices and their lines, history and
documents, Finance exports of demo invoices, background jobs and audit entries about them).
What is kept: everything else, including the administrator who loaded or removes the demo.
"""

from typing import Any

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import get_settings
from .models import (
    AuditLog, Contract, Document, FinanceExport, FinanceExportItem, FlightLog, ImportBatch, Invoice, InvoiceEvent,
    InvoiceLine, JobRun, RateVersion, ServiceType, Station, Tolerance, User, UserStation, Vendor,
)
from .storage import get_storage


class DemoError(Exception):
    pass


def _ids(db: Session, query) -> list:
    return list(db.execute(query).scalars())


def status(db: Session) -> dict[str, Any]:
    ds = _ids(db, select(Station.id).where(Station.is_demo.is_(True)))
    dv = _ids(db, select(Vendor.id).where(Vendor.is_demo.is_(True)))
    du = _ids(db, select(User.id).where(User.is_demo.is_(True)))
    count = lambda q: db.execute(select(func.count()).select_from(q.subquery())).scalar_one()  # noqa: E731
    real_business = count(select(Station.id).where(Station.is_demo.is_(False))) + count(select(Vendor.id).where(Vendor.is_demo.is_(False)))
    return {
        "loaded": bool(ds or dv or du),
        "can_load": not (ds or dv or du) and real_business == 0 and not get_settings().is_production,
        "load_blocked_reason": ("Demo data cannot be loaded in production." if get_settings().is_production else
                                "Demo data can only be loaded into a system with no stations or vendors of its own yet."
                                if real_business else None),
        "counts": {
            "stations": len(ds), "vendors": len(dv), "people": len(du),
            "flight_records": count(select(FlightLog.id).where(FlightLog.station_id.in_(ds))),
            "invoices": count(select(Invoice.id).where(or_(Invoice.station_id.in_(ds), Invoice.vendor_id.in_(dv)))),
            "contracts": count(select(Contract.id).where(or_(Contract.station_id.in_(ds), Contract.vendor_id.in_(dv)))),
        },
    }


def remove_demo(db: Session) -> dict[str, int]:
    """Delete all demo data in one transaction. Raises DemoError (and changes nothing) if real
    records depend on demo records, for example a real invoice verified by a demo person."""
    ds = _ids(db, select(Station.id).where(Station.is_demo.is_(True)))
    dv = _ids(db, select(Vendor.id).where(Vendor.is_demo.is_(True)))
    du = _ids(db, select(User.id).where(User.is_demo.is_(True)))
    if not (ds or dv or du):
        raise DemoError("There is no demo data to remove.")
    db.execute(text("SET LOCAL afin.purge_demo = 'on'"))
    removed: dict[str, int] = {}
    gone: set[str] = {str(i) for i in ds + dv + du}
    files: list[str] = []

    inv_ids = _ids(db, select(Invoice.id).where(or_(Invoice.station_id.in_(ds), Invoice.vendor_id.in_(dv))))
    gone |= {str(i) for i in inv_ids}
    doc_ids = [d for d in _ids(db, select(Invoice.document_id).where(Invoice.id.in_(inv_ids))) if d]
    # Finance exports made only of demo invoices go with them.
    export_ids = _ids(db, select(FinanceExportItem.export_id).where(FinanceExportItem.invoice_id.in_(inv_ids)).distinct())
    db.execute(delete(FinanceExportItem).where(FinanceExportItem.invoice_id.in_(inv_ids)))
    empty_exports = _ids(db, select(FinanceExport.id).where(FinanceExport.id.in_(export_ids), ~FinanceExport.items.any()))
    doc_ids += [d for d in _ids(db, select(FinanceExport.document_id).where(FinanceExport.id.in_(empty_exports))) if d]
    removed["finance_exports"] = db.execute(delete(FinanceExport).where(FinanceExport.id.in_(empty_exports))).rowcount
    gone |= {str(i) for i in empty_exports}
    db.execute(delete(InvoiceEvent).where(InvoiceEvent.invoice_id.in_(inv_ids)))
    db.execute(delete(InvoiceLine).where(InvoiceLine.invoice_id.in_(inv_ids)))  # exceptions cascade
    removed["invoices"] = db.execute(delete(Invoice).where(Invoice.id.in_(inv_ids))).rowcount

    flight_ids = _ids(db, select(FlightLog.id).where(FlightLog.station_id.in_(ds)))
    gone |= {str(i) for i in flight_ids}
    removed["flight_records"] = db.execute(delete(FlightLog).where(FlightLog.id.in_(flight_ids))).rowcount  # services cascade
    db.execute(delete(ImportBatch).where(ImportBatch.station_id.in_(ds)))

    contract_ids = _ids(db, select(Contract.id).where(or_(Contract.station_id.in_(ds), Contract.vendor_id.in_(dv))))
    rate_ids = _ids(db, select(RateVersion.id).where(RateVersion.contract_id.in_(contract_ids)))
    gone |= {str(i) for i in contract_ids + rate_ids}
    db.execute(delete(RateVersion).where(RateVersion.id.in_(rate_ids)))
    removed["contracts"] = db.execute(delete(Contract).where(Contract.id.in_(contract_ids))).rowcount

    doc_ids += _ids(db, select(Document.id).where(Document.station_id.in_(ds)))
    # Files uploaded by demo people that nothing kept refers to any more (for example a replaced PDF).
    by_demo = set(_ids(db, select(Document.id).where(Document.uploaded_by.in_(du)))) - set(doc_ids)
    still_used = set(_ids(db, select(Invoice.document_id).where(Invoice.document_id.in_(by_demo)))) | \
        set(_ids(db, select(FinanceExport.document_id).where(FinanceExport.document_id.in_(by_demo))))
    if still_used:
        raise DemoError("Real invoices or exports use files uploaded by demo people, so demo data cannot be removed. "
                        "Nothing was changed.")
    doc_ids += list(by_demo)
    files = _ids(db, select(Document.storage_key).where(Document.id.in_(doc_ids)))
    gone |= {str(i) for i in doc_ids}
    removed["documents"] = db.execute(delete(Document).where(Document.id.in_(doc_ids))).rowcount

    jobs = db.execute(select(JobRun.id, JobRun.args)).all()
    stale = [j for j, args in jobs if any(str(v) in gone for v in (args or {}).values())]
    removed["background_jobs"] = db.execute(delete(JobRun).where(JobRun.id.in_(stale))).rowcount
    removed["audit_entries"] = db.execute(delete(AuditLog).where(or_(
        AuditLog.actor_id.in_(du), AuditLog.station_id.in_(ds), AuditLog.entity_id.in_(gone)))).rowcount

    db.execute(delete(UserStation).where(or_(UserStation.user_id.in_(du), UserStation.station_id.in_(ds))))
    try:
        with db.begin_nested():
            removed["people"] = db.execute(delete(User).where(User.id.in_(du))).rowcount  # approval permissions cascade
            removed["stations"] = db.execute(delete(Station).where(Station.id.in_(ds))).rowcount
            removed["vendors"] = db.execute(delete(Vendor).where(Vendor.id.in_(dv))).rowcount
    except IntegrityError as exc:
        raise DemoError("Some of your own records still refer to demo stations, vendors or people (for example a "
                        "record entered by a demo person at a real station), so demo data cannot be removed. "
                        f"Nothing was changed. Detail: {str(exc.orig).splitlines()[0][:200]}") from None

    # Demo services and tolerances go unless real records now use them; those are kept as real.
    from .models import FlightService
    used = set(_ids(db, select(RateVersion.service_code))) | set(_ids(db, select(FlightService.service_code))) | \
        set(_ids(db, select(InvoiceLine.service_code)))
    demo_services = _ids(db, select(ServiceType.code).where(ServiceType.is_demo.is_(True)))
    removed["services"] = db.execute(delete(ServiceType).where(ServiceType.code.in_([c for c in demo_services if c not in used]))).rowcount
    db.execute(update(ServiceType).where(ServiceType.is_demo.is_(True)).values(is_demo=False))
    currencies = set(_ids(db, select(Contract.currency)))
    db.execute(delete(Tolerance).where(Tolerance.is_demo.is_(True), Tolerance.currency.not_in(currencies or {"---"})))
    db.execute(update(Tolerance).where(Tolerance.is_demo.is_(True)).values(is_demo=False))
    db.flush()
    db.execute(text("SET LOCAL afin.purge_demo = 'off'"))

    # Files last: if the database work had failed, nothing would have been deleted from storage.
    _pending_files.extend(files)
    return removed


_pending_files: list[str] = []


def delete_files_after_commit() -> int:
    """Best effort: a file left behind is unreachable (its database row is gone) and harmless."""
    storage, n = get_storage(), 0
    while _pending_files:
        key = _pending_files.pop()
        try:
            storage.delete(key)
            n += 1
        except Exception:
            pass
    return n


