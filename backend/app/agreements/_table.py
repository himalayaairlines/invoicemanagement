"""Shared loader for agreements written as a table of rows:

    (code, section, service, unit, category, aircraft types, versions, options)
      versions: [(amount, effective_from, effective_to, mtow_from_kg, mtow_to_kg)]   amount None = on quotation
      options:  up = part units rounded up, min = minimum chargeable quantity, percent = (percent, "CODE,CODE"),
                unclear = what the source leaves open (the rate is flagged), note = added to the source note

Everything is created as DRAFT; a second contract-team member approves after checking against the source.
"""
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Contract, RateVersion, ServiceType, Station, User, Vendor

UNCLEAR = "TO BE CONFIRMED"


def count_rates(services) -> int:
    return sum(max(len(s[6]), 1) for s in services)


def apply_order(db: Session, services, preselected: list[str], first: int, rest: int) -> None:
    """The invoice's lines first, in the invoice's order, then the rest of the agreement."""
    for i, row in enumerate(services):
        st = db.get(ServiceType, row[0])
        if st is None:
            continue
        st.name, st.unit, st.category, st.aircraft_types = row[2], row[3], row[4], row[5]
        st.preselected = row[0] in preselected
        st.sort_order = first + preselected.index(row[0]) if st.preselected else rest + i
    db.flush()


def _rates(mod, contract: Contract, entered_by: User, row) -> list[RateVersion]:
    code, section, name, unit, category, aircraft, versions, opts = row
    note = f"{mod.SOURCE}, {section}" + (f". {opts['note']}" if opts.get("note") else "")
    if opts.get("unclear"):
        note = f"{UNCLEAR}: {opts['unclear']}. " + note
    common = dict(contract_id=contract.id, service_code=code, status="DRAFT", created_by=entered_by.id,
                  round_up=bool(opts.get("up")), min_quantity=Decimal(opts["min"]) if opts.get("min") else None,
                  source_note=note[:200])
    made = []
    if opts.get("percent"):
        pct, of = opts["percent"]
        made.append(RateVersion(unit_rate=Decimal(0), basis="PERCENT", percent=Decimal(pct), percent_of=of,
                                effective_from=mod.START, effective_to=getattr(mod, "END", None), **common))
    for amount, start, end, lo, hi in versions:
        made.append(RateVersion(unit_rate=Decimal(amount or 0), on_quotation=amount is None, effective_from=start or mod.START,
                                effective_to=end, mtow_from_kg=lo, mtow_to_kg=hi, **common))
    return made


def add_missing(db: Session, mod, contract: Contract, entered_by: User) -> list[str]:
    """Services of module `mod` that the loaded contract does not have yet: added with DRAFT rates."""
    have = set(db.execute(select(RateVersion.service_code).where(RateVersion.contract_id == contract.id)).scalars())
    added = []
    for row in mod.SERVICES:
        if row[0] in have:
            continue
        if db.get(ServiceType, row[0]) is None:
            db.add(ServiceType(code=row[0], name=row[2], unit=row[3], category=row[4], sgha_section=row[1],
                               common=False, aircraft_types=row[5], sort_order=900))
            db.flush()
        for rv in _rates(mod, contract, entered_by, row):
            db.add(rv)
        added.append(row[2])
    db.flush()
    mod.apply_order(db)
    return [f"{len(added)} service(s) added: " + ", ".join(added)] if added else []


def refresh_rates(db: Session, mod, contract: Contract, entered_by: User) -> list[str]:
    """Rates of the loaded contract that no longer match module `mod` (a corrected schedule): their DRAFT versions are
    removed and the module's versions entered as DRAFT; an APPROVED version is retired, so a contract-team member
    approves the corrected one. A service already matching is left alone, so running this again changes nothing."""
    changed = []
    for row in mod.SERVICES:
        code, versions, opts = row[0], row[6], row[7]
        want = sorted(("UNIT", Decimal(a or 0), s or mod.START, e, None, None) for a, s, e, _lo, _hi in versions)
        if opts.get("percent"):
            pct, of = opts["percent"]
            want = sorted(want + [("PERCENT", Decimal(0), mod.START, getattr(mod, "END", None), Decimal(pct), of)])
        live = db.execute(select(RateVersion).where(RateVersion.contract_id == contract.id, RateVersion.service_code == code,
                                                    RateVersion.status != "RETIRED")).scalars().all()
        have = sorted((r.basis, r.unit_rate, r.effective_from, r.effective_to,
                       None if r.percent is None else r.percent.normalize() if r.basis == "PERCENT" else None,
                       r.percent_of if r.basis == "PERCENT" else None) for r in live)
        want = [(b, u, s, e, None if p is None else p.normalize(), o) for b, u, s, e, p, o in want]
        if not live or have == want:
            continue
        for r in live:
            if r.status == "DRAFT":
                db.delete(r)
            else:
                r.status = "RETIRED"
        db.flush()
        for rv in _rates(mod, contract, entered_by, row):
            db.add(rv)
        st = db.get(ServiceType, code)
        if st is not None:
            st.name, st.unit = row[2], row[3]
        changed.append(row[2])
    db.flush()
    return [f"{len(changed)} rate(s) corrected: " + ", ".join(changed)] if changed else []


def load(db: Session, mod, station: Station, entered_by: User, demo: bool = False):
    """Create the vendor, catalogue entries, contract and DRAFT rates of module `mod`. Returns (contract, clear, unclear)."""
    if db.execute(select(Contract).where(Contract.reference == mod.CONTRACT_REF)).scalar_one_or_none():
        raise ValueError(f"Contract {mod.CONTRACT_REF} is already loaded")
    vendor = db.execute(select(Vendor).where(Vendor.code == mod.VENDOR[0])).scalar_one_or_none()
    if vendor is None:
        vendor = Vendor(code=mod.VENDOR[0], name=mod.VENDOR[1], is_demo=demo)
        db.add(vendor)
        db.flush()
    contract = Contract(vendor_id=vendor.id, station_id=station.id, reference=mod.CONTRACT_REF, currency=mod.CURRENCY,
                        valid_from=mod.START, valid_to=getattr(mod, "END", None), notes=mod.NOTES[:600],
                        invoice_kind=mod.INVOICE_KIND, payment_terms_days=getattr(mod, "PAYMENT_TERMS_DAYS", None))
    db.add(contract)
    db.flush()
    clear: list[RateVersion] = []
    unclear: list[RateVersion] = []
    for code, section, name, unit, category, aircraft, versions, opts in mod.SERVICES:
        if db.get(ServiceType, code) is None:
            db.add(ServiceType(code=code, name=name, unit=unit, category=category, sgha_section=section, is_demo=demo,
                               common=False, aircraft_types=aircraft, sort_order=900))
            db.flush()
        note = f"{mod.SOURCE}, {section}" + (f". {opts['note']}" if opts.get("note") else "")
        if opts.get("unclear"):
            note = f"{UNCLEAR}: {opts['unclear']}. " + note
        common = dict(contract_id=contract.id, service_code=code, status="DRAFT", created_by=entered_by.id,
                      round_up=bool(opts.get("up")), min_quantity=Decimal(opts["min"]) if opts.get("min") else None,
                      source_note=note[:200])
        made = []
        if opts.get("percent"):
            pct, of = opts["percent"]
            made.append(RateVersion(unit_rate=Decimal(0), basis="PERCENT", percent=Decimal(pct), percent_of=of,
                                    effective_from=mod.START, effective_to=getattr(mod, "END", None), **common))
        for amount, start, end, lo, hi in versions:
            made.append(RateVersion(unit_rate=Decimal(amount or 0), on_quotation=amount is None, effective_from=start or mod.START,
                                    effective_to=end, mtow_from_kg=lo, mtow_to_kg=hi, **common))
        for rv in made:
            db.add(rv)
            (unclear if opts.get("unclear") else clear).append(rv)
    db.flush()
    mod.apply_order(db)
    return contract, clear, unclear
