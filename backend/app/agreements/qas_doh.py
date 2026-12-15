"""Qatar Aviation Services, Doha (DOH): Amendment No. 1 to Annex B 2.0, contract QTR-CNT-2024-2130.

Transcribed from the signed amendment (SGHA January 2018, simplified procedure), effective 1 April 2024,
valid to 31 March 2027, all charges in QAR. Every row below is one row of the document.

Dates: clause 22.3 fixes all charges until 31 March 2025. From 1 April 2025 they rise by the State of
Qatar CPI for the previous 12 months, at least 2.5%, and never fall. QAS's rate sheet "Rate increase
April 2026" gives the later rates: +2.5% from 1 April 2025 and a further +2.62% from 1 April 2026 (to
31 March 2027). QAS invoices the rounded rate (13,868 for 13,867.66; 5.40 for 5.36), so the rates of those
two periods are held rounded the same way; the sheet's exact figure is kept in each rate's source note.

Four amounts were distorted in the scanned amendment (OFP 50-150 pages, ATS flight plan, FHL update,
lead agent). The rate sheet confirms them as 116, 37, 51 and 422, so they are no longer flagged.

    python -m app.agreements.qas_doh --entered-by admin@airline.example

loads everything as DRAFT rates entered by that administrator. A second administrator then approves
them (Administration > Contracts > Approve drafts) after checking them against the signed copy.
"""
import argparse
import sys
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Contract, RateVersion, ServiceType, Station, User, Vendor

CONTRACT_REF = "QTR-CNT-2024-2130"
VENDOR = ("QAS", "Qatar Aviation Services")
CURRENCY = "QAR"
START, FIXED_UNTIL, END = date(2024, 4, 1), date(2025, 3, 31), date(2027, 3, 31)
PAYMENT_TERMS_DAYS = 30        # para 7.1(b): settle within thirty days of the date of the invoice
ESCALATION_MIN_PCT = "2.50"    # para 22.3
NOTES = ("Amendment No.1 to Annex B 2.0 (SGHA Jan 2018), Doha. Charges fixed to 31 Mar 2025; +2.5% from 1 Apr 2025 and "
         "+2.62% from 1 Apr 2026 (QAS rate sheet), CPI clause: minimum 2.5%, never decreased. Monthly invoice; "
         "settlement through the IATA Clearing House or locally in QAR within 30 days of invoice date. "
         "Items marked t.b.i are charged on quotation.")
STATION_HINT = "DOH"
TBI = "t.b.i"
UNCLEAR = "UNCLEAR IN SCAN"

# Paragraph 1.2: (code, name, unit, category, aircraft types, [(from, to, rate)])
BASIC = [
    ("TURN_A320", "Turnaround handling A319/A320", "per turn", "Basic handling", "A319,A320",
     [(date(2024, 4, 1), date(2024, 7, 31), "12556"), (date(2024, 8, 1), FIXED_UNTIL, "13184")]),
    ("CARGO_IMPEXP", "Cargo handling, import and export", "per kg", "Cargo", None,
     [(date(2024, 4, 1), date(2024, 7, 31), "0.23"), (date(2024, 8, 1), FIXED_UNTIL, "0.25")]),
    ("CARGO_TRANSIT", "Cargo handling, transit", "per kg", "Cargo", None,
     [(date(2024, 4, 1), date(2024, 7, 31), "0.11"), (date(2024, 8, 1), FIXED_UNTIL, "0.12")]),
    ("ULD_PLASTIC", "ULD build-up material: plastic sheet (if provided by QAS)", "per sheet", "Cargo", None,
     [(START, FIXED_UNTIL, "72")]),
    ("ULD_SHRINK", "ULD build-up material: shrink wrap (if provided by QAS)", "per wrap", "Cargo", None,
     [(START, FIXED_UNTIL, "31")]),
]

# Paragraph 2.1 additional charges, in document order:
# (code, SGHA section, service, unit, category, amount | TBI, options)
#   options: min = minimum chargeable quantity, up = "or part thereof" (round up), common = station grid column,
#            unclear = note on an amount that cannot be read with certainty
ADDITIONAL = [
    # ---- page 2 ----
    ("STN_MGMT", "1.4", "Full station management (dedicated staff)", "per month", "Management", TBI, {}),
    ("SUPERVISOR", "1.4.1 (b)", "Supervisor (non-exclusive, minimum 4 hours)", "per hour", "Management", "128.00", {"min": "4"}),
    ("UMNR", "2.1.3 (a)(1)", "Unaccompanied minors", "per passenger", "Passenger", "98.00", {}),
    ("PRM_WCHR", "2.1.3 (a)(2)", "PRMs", "per WCHR", "Passenger", "98.00", {}),
    ("INAD_PAX", "2.1.3 (a)(4)(5)", "Inadmissible passenger handling", "per passenger", "Passenger", "132.00", {}),
    ("AMBULIFT", "2.1.3 (a)(6)", "Ambulift", "per trip", "Passenger", "502.00", {}),
    ("VIP_LOUNGE", "2.1.3 (b)(7)", "VIP lounge", "per passenger", "Passenger", "226.00", {}),
    ("MEAL_VOUCHER", "2.1.4 (b-1)", "Meal vouchers", "per voucher", "Passenger", "39.00", {}),
    ("LAND_VIP", "2.1.4 (b-3)", "Landside ground transportation, VIP vehicle", "per one way trip", "Passenger", TBI, {}),
    ("LAND_COACH", "2.1.4 (b-3)", "Landside ground transportation, coach", "per one way trip", "Passenger", TBI, {}),
    ("HOTEL_PAX", "2.1.4 (b-4)", "Hotel accommodation", "as per agreed rates", "Passenger", TBI, {}),
    ("PERSONNEL", "2.1.4 (a-5)", "Personnel", "per hour per agent", "Passenger", "97.00", {}),
    ("BAG_STORAGE", "2.1.5", "Storage of baggage in the bonded store", "per bag per day exceeding 3 days", "Baggage", "36.40", {}),
    ("CHECKIN_ADDL", "2.1.8 (b-1)", "Additional check-in counter", "per check-in position per hour", "Passenger", "234.00", {}),
    ("TICKETING", "2.1.9 (a-e)", "Ticketing / sales functions", "per event", "Passenger", "31.00", {}),
    ("HANDBAG_AGENT", "2.2.15 (a)", "Hand bag check (dedicated agent)", "per agent", "Baggage", "97.00", {}),
    ("HANDBAG_FEE", "2.2.15 (a)", "Hand baggage (fee collection at the gate)", "per flight", "Baggage", "313.00", {}),
    ("BAG_DLV_10", "2.3.4 (a-5)", "Delivery of mishandled baggage (up to 10 km)", "per delivery", "Baggage", "56.00", {}),
    ("BAG_DLV_20", "2.3.4 (a-5)", "Delivery of mishandled baggage (10.1 to 20 km)", "per delivery", "Baggage", "96.00", {}),
    ("BAG_DLV_30", "2.3.4 (a-5)", "Delivery of mishandled baggage (20.1 to 30 km)", "per delivery", "Baggage", "135.00", {}),
    ("BAG_DLV_30P", "2.3.4 (a-5)", "Delivery of mishandled baggage (30.1 km onwards)", "per delivery", "Baggage", "169.00", {}),
    ("GPU_28V_NB", "3.4.1 (1)", "Ground power unit 28V, narrow body", "per hour (minimum one hour)", "Ramp", "625.00", {"min": "1", "common": True}),
    ("GPU_115V_WB", "3.4.1 (1)", "Ground power unit 115V, wide body", "per hour (minimum one hour)", "Ramp", "738.00", {"min": "1"}),
    ("ACU_NB", "3.4.1 (3)", "Air conditioner unit, single hose (narrow body)", "per hour (minimum one hour)", "Ramp", "625.00", {"min": "1"}),
    ("ACU_WB", "3.4.1 (3)", "Air conditioner unit, double hose (wide body)", "per hour (minimum one hour)", "Ramp", "851.00", {"min": "1"}),
    ("ASU_NB", "3.4.1 (5)", "Air starter unit, single hose (narrow body)", "per engine start", "Ramp", "625.00", {}),
    ("ASU_WB", "3.4.1 (5)", "Air starter unit, double hose (wide body)", "per engine start", "Ramp", "738.00", {}),
    ("PAX_BUS", "3.6.2 (a)(1)", "Passenger bus", "per bus, one way trip", "Ramp", "114.00", {"common": True}),
    ("CREW_BUS", "3.6.2 (a)(2)", "Crew bus", "per bus, one way trip", "Ramp", "114.00", {}),
    ("SAFEGUARD", "3.6.9", "Safeguard of loads, valuables (mandatory)", "per trip", "Ramp", "780.00", {}),
    # ---- page 3 ----
    ("PUSH_ADDL_NB", "3.8.1 (a-1)", "Push back, narrow body (first push included in basic handling)", "per additional push", "Ramp", "625.00", {}),
    ("PUSH_ADDL_WB", "3.8.1 (a-1)", "Push back, wide body (first push included in basic handling)", "per additional push", "Ramp", "625.00", {}),
    ("TOW_NB", "3.8.1 (a-2)", "Towing, narrow body", "per one way tow", "Ramp", "340.00", {}),
    ("TOW_WB", "3.8.1 (a-2)", "Towing, wide body", "per one way tow", "Ramp", "510.00", {}),
    ("PPE_NB", "3.10", "PPE equipment, narrow body", "per flight", "Cabin", "269.00", {}),
    ("PPE_WB", "3.10", "PPE equipment, wide body", "per flight", "Cabin", "456.00", {}),
    ("CLEAN_ADDL_NB", "3.10.1/3.10.3", "Additional cabin cleaning, narrow body", "per flight", "Cabin", "374.00", {}),
    ("CLEAN_ADDL_WB", "3.10.1/3.10.3", "Additional cabin cleaning, wide body", "per flight", "Cabin", "625.00", {}),
    ("WASTE_NB", "3.10.2", "Disposal of waste, narrow body", "per flight", "Cabin", "49.00", {}),
    ("WASTE_WB", "3.10.2", "Disposal of waste, wide body", "per flight", "Cabin", "99.00", {}),
    ("DISINF_NB", "3.10.4 (a)", "Cabin disinfection, narrow body aircraft", "per flight", "Cabin", "862.00", {}),
    ("DISINF_WB", "3.10.4 (a)", "Cabin disinfection, wide body aircraft", "per flight", "Cabin", "1866.00", {}),
    ("LAVATORY", "3.11", "Lavatory service, narrow or wide body", "per one service", "Ramp", "436.00", {}),
    ("WATER", "3.12", "Water service, narrow or wide body", "per one service", "Ramp", "436.00", {}),
    ("MET_FOLDER", "4.3.2 (b)(1)", "Arrange for MET folder", "per flight", "Flight operations", "99.00", {}),
    ("OFP_50", "4.3.4", "Operational flight plan, printing up to 50 pages", "per flight", "Flight operations", "99.00", {}),
    ("OFP_150", "4.3.4", "Operational flight plan, printing 50 to 150 pages", "per flight", "Flight operations", "116.00", {}),
    ("OFP_150P", "4.3.4", "Operational flight plan, printing above 150 pages", "per flight", "Flight operations", "140.00", {}),
    ("ATC_FPL", "4.3.5", "File the ATC flight plan", "per flight filed", "Flight operations", "37.00", {}),
    ("FWB_UPDATE", "", "FWB/CBV updating charges", "per transaction", "Cargo", "51.00", {}),
    ("FHL_UPDATE", "", "FHL updating charges", "per transaction", "Cargo", "51.00", {}),
    ("LEAD_AGENT", "", "Customer services, lead agent (maximum 4 hours)", "per flight", "Passenger", "422.00", {}),
    ("LEAD_AGENT_HR", "", "Customer services, lead agent: additional hour thereafter", "per hour", "Passenger", "106.00", {}),
    ("CREW_HOTEL", "4.4.2", "Crew hotel accommodation, layover", "per room per night", "Crew", TBI, {}),
    ("CREW_TRANSPORT", "4.4.3", "Crew transportation airport/hotel/airport", "per coach per one way trip", "Crew", TBI, {}),
    ("CREW_COORD", "4.4.4", "Crew coordination charges", "per flight", "Crew", "374.00", {}),
    ("FLT_SUPERVISOR", "", "Dedicated flight supervisor (3 hours)", "per flight", "Management", "374.00", {}),
    ("CUTE", "6.2.1 (c)(2)", "CUTE charges", "per pax", "Passenger", "5.60", {"common": True}),
    ("DCS", "6.2.1 (c)(2)", "DCS (handling company)", "per pax", "Passenger", "5.10", {}),
    ("MANPOWER_SK", "", "Manpower (skilled)", "per hour or part thereof", "Management", "97.00", {"up": True}),
    ("MANPOWER_UNSK", "", "Manpower (unskilled)", "per hour or part thereof", "Management", "76.00", {"up": True}),
    ("BAG_RECON", "7.1.4 (a)(1)", "Automatic baggage reconciliation", "per flight", "Baggage", "374.00", {}),
    ("LMC_OFFLOAD", "7.1.4 (a)(4)", "Last minute offload baggage (LMC)", "per flight", "Baggage", "502.00", {}),
    ("BP_RECON", "7.1.4 (a)(2)", "Reconciliation of boarding pass", "per flight", "Baggage", "313.00", {}),
]


INVOICE_KIND = "GROUND_HANDLING"
CONFIRMED = {"OFP_150": "116.00", "ATC_FPL": "37.00", "FHL_UPDATE": "51.00", "LEAD_AGENT": "422.00"}
SHEET = "QAS rate sheet 'Rate increase April 2026'"
# (from, to, factor on the rate fixed to 31 Mar 2025)
LATER = [(date(2025, 4, 1), date(2026, 3, 31), Decimal("1.025")),
         (date(2026, 4, 1), END, Decimal("1.025") * Decimal("1.0262"))]
# VIP lounge is the exception on the sheet: QAR 226 unchanged, then 229.41 from 26 April 2026.
VIP_LOUNGE_LATER = [(date(2025, 4, 1), date(2026, 4, 25), "226.00", "226.00"), (date(2026, 4, 26), END, "229.41", "229.41")]

# The lines of QAS's invoice summary, with its names and in its order: already on every new Doha flight at quantity 0.
PRESELECTED = [
    ("TURN_A320", "Basic handling turnaround A319/A320"),       # at the top, as the station asked
    ("ACU_NB", "Aircraft cooling unit (ACU), single hose (NB)"), ("AMBULIFT", "Ambulift"), ("CREW_BUS", "Crew bus"), ("CREW_COORD", "Crew coordination"),
    ("DCS", "D.C.S. (handling company)"), ("GPU_28V_NB", "Ground power unit (GPU), NB"), ("PAX_BUS", "Pax bus"),
    ("WASTE_NB", "Solid waste disposal (NB)"), ("LAVATORY", "Toilet service, NB"), ("UMNR", "Unaccompanied minor"),
    ("WATER", "Water service, NB"), ("PRM_WCHR", "Wheel chair (PRMs)"),
]
MOST_USED = "Ground handling invoice (QAS)"
CARGO_LINE = "CARGO_IMPEXP"


def invoiced(rate: Decimal) -> Decimal:
    """The rate as QAS puts it on the invoice: whole QAR from 10 up, one decimal from 1 to 10, as given below 1."""
    step = Decimal("1") if rate >= 10 else Decimal("0.1") if rate >= 1 else Decimal("0.0001")
    return rate.quantize(step, rounding=ROUND_HALF_UP)


def later_versions(code: str, fixed: str) -> list[tuple[date, date, Decimal, str]]:
    """(from, to, rate held, exact figure on the sheet) for the periods after 31 March 2025."""
    if code == "VIP_LOUNGE":
        return [(a, b, Decimal(r), exact) for a, b, r, exact in VIP_LOUNGE_LATER]
    out = []
    for start, end, factor in LATER:
        exact = Decimal(fixed) * factor
        out.append((start, end, invoiced(exact), f"{exact.quantize(Decimal('0.00001')).normalize():f}"))
    return out


def _fixed_rates() -> dict[str, str]:
    """Each service's rate fixed to 31 March 2025 (not the 'to be informed' ones)."""
    out = {code: versions[-1][2] for code, _n, _u, _c, _a, versions in BASIC}
    out.update({code: amount for code, _s, _n, _u, _c, amount, _o in ADDITIONAL if amount != TBI})
    return out


def apply_order(db: Session) -> None:
    """The invoice's lines first, under the invoice's names; everything else keeps its place."""
    for i, (code, name) in enumerate(PRESELECTED):
        st = db.get(ServiceType, code)
        if st is not None:
            st.name, st.category, st.sort_order, st.preselected = name, MOST_USED, 50 + i, True
    # Cargo handling is on every Doha flight too, under its own heading (its quantity comes from the flight's cargo in
    # and out, and can be typed over).
    st = db.get(ServiceType, CARGO_LINE)
    if st is not None:
        st.preselected, st.sort_order = True, 50 + len(PRESELECTED)
    for code, unit in (("ULD_PLASTIC", "per sheet"), ("ULD_SHRINK", "per wrap")):   # units given by the rate sheet
        st = db.get(ServiceType, code)
        if st is not None:
            st.unit = unit
    db.flush()


def add_later_rates(db: Session, contract: Contract, entered_by: User) -> list[RateVersion]:
    """On a contract loaded from an earlier version: add the 2025-26 and 2026-27 rates that are missing (as
    drafts), and put the four amounts the rate sheet confirmed onto drafts still flagged as unclear."""
    have = {(r.service_code, r.effective_from): r for r in db.execute(
        select(RateVersion).where(RateVersion.contract_id == contract.id, RateVersion.status != "RETIRED")).scalars()}
    template = {}
    for r in have.values():
        template.setdefault(r.service_code, r)
    for code, amount in CONFIRMED.items():
        r = have.get((code, START))
        if r is not None and r.status == "DRAFT" and UNCLEAR in r.source_note:
            r.unit_rate = Decimal(amount)
            r.source_note = f"{CONTRACT_REF} para 2.1; amount confirmed by {SHEET}"[:200]
    made = []
    for code, fixed in _fixed_rates().items():
        like = template.get(code)
        for start, end, rate, exact in later_versions(code, fixed):
            if (code, start) in have or like is None:
                continue
            rv = RateVersion(contract_id=contract.id, service_code=code, unit_rate=rate, effective_from=start, effective_to=end,
                             min_quantity=like.min_quantity, round_up=like.round_up, status="DRAFT", created_by=entered_by.id,
                             source_note=f"{SHEET}: {exact}; held as invoiced by QAS"[:200])
            db.add(rv)
            made.append(rv)
    contract.invoice_kind = INVOICE_KIND
    db.flush()
    apply_order(db)
    return made


def summary() -> dict:
    return {"title": "Doha, Qatar Aviation Services", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY, "station_hint": STATION_HINT,
            "valid_from": START.isoformat(), "valid_to": END.isoformat(), "services": len(BASIC) + len(ADDITIONAL),
            "rates": sum(len(r[5]) for r in BASIC) + len(ADDITIONAL) + sum(len(later_versions(c, f)) for c, f in _fixed_rates().items()),
            "unclear": sum(1 for r in ADDITIONAL if r[6].get("unclear"))}


def load(db: Session, station: Station, entered_by: User, demo: bool = False) -> tuple[Contract, list[RateVersion], list[RateVersion]]:
    """Create the vendor, catalogue entries, contract and DRAFT rates. Returns (contract, clear, unclear)."""
    if db.execute(select(Contract).where(Contract.reference == CONTRACT_REF)).scalar_one_or_none():
        raise ValueError(f"Contract {CONTRACT_REF} is already loaded")
    vendor = db.execute(select(Vendor).where(Vendor.code == VENDOR[0])).scalar_one_or_none()
    if vendor is None:
        vendor = Vendor(code=VENDOR[0], name=VENDOR[1], is_demo=demo)
        db.add(vendor)
        db.flush()
    contract = Contract(vendor_id=vendor.id, station_id=station.id, reference=CONTRACT_REF, currency=CURRENCY,
                        valid_from=START, valid_to=END, payment_terms_days=PAYMENT_TERMS_DAYS,
                        escalation_min_pct=Decimal(ESCALATION_MIN_PCT), notes=NOTES, invoice_kind=INVOICE_KIND)
    db.add(contract)
    db.flush()

    def catalogue(code, name, unit, category, section, common, aircraft, order):
        if db.get(ServiceType, code) is None:
            db.add(ServiceType(code=code, name=name, unit=unit, category=category, sgha_section=section, is_demo=demo,
                               common=common, aircraft_types=aircraft, sort_order=order))

    clear: list[RateVersion] = []
    unclear: list[RateVersion] = []
    order = 100
    for code, name, unit, category, aircraft, versions in BASIC:
        order += 1
        catalogue(code, name, unit, category, "Annex B 1.2", code == "TURN_A320", aircraft, order)
        db.flush()
        for start, end, rate in versions:
            rv = RateVersion(contract_id=contract.id, service_code=code, unit_rate=Decimal(rate), effective_from=start,
                             effective_to=end, status="DRAFT", created_by=entered_by.id,
                             source_note=f"{CONTRACT_REF} para 1.2")
            db.add(rv)
            clear.append(rv)
    for code, section, name, unit, category, amount, opts in ADDITIONAL:
        order += 1
        catalogue(code, name, unit, category, section, bool(opts.get("common")), None, order)
        db.flush()
        tbi = amount == TBI
        note = f"{CONTRACT_REF} para 2.1" + (f", section {section}" if section else "")
        if tbi:
            note += ". To be informed: charged on quotation"
        if opts.get("unclear"):
            note = f"{UNCLEAR}: {opts['unclear']}. Check the signed original. " + note
        rv = RateVersion(contract_id=contract.id, service_code=code, unit_rate=Decimal("0") if tbi else Decimal(amount),
                         effective_from=START, effective_to=END if tbi else FIXED_UNTIL, on_quotation=tbi,
                         min_quantity=Decimal(opts["min"]) if opts.get("min") else None, round_up=bool(opts.get("up")),
                         status="DRAFT", created_by=entered_by.id, source_note=note[:200])
        db.add(rv)
        (unclear if opts.get("unclear") else clear).append(rv)
    db.flush()
    clear += add_later_rates(db, contract, entered_by)
    return contract, clear, unclear


def main() -> None:
    from ..db import session_scope
    from ..deps import audit
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--entered-by", required=True, help="email of the administrator recorded as having entered the rates")
    parser.add_argument("--station", default="DOH")
    args = parser.parse_args()
    with session_scope() as db:
        admin = db.execute(select(User).where(User.email == args.entered_by.lower(), User.role == "ADMIN")).scalar_one_or_none()
        station = db.execute(select(Station).where(Station.code == args.station)).scalar_one_or_none()
        if admin is None or station is None:
            sys.exit("The administrator and the station must exist first.")
        try:
            contract, clear, unclear = load(db, station, admin)
        except ValueError as exc:
            sys.exit(str(exc))
        audit(db, admin, "contract.loaded", "contract", contract.id, station.id, reference=CONTRACT_REF,
              drafts=len(clear) + len(unclear), unclear=[r.service_code for r in unclear])
        print(f"{CONTRACT_REF}: {len(clear) + len(unclear)} draft rates entered for {station.code}. "
              f"{len(unclear)} need checking against the original before approval: "
              + ", ".join(r.service_code for r in unclear))


if __name__ == "__main__":
    main()
