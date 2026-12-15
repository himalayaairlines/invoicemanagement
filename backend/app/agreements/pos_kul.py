"""Kuala Lumpur (KUL): Pos Aviation Sdn Bhd, Annex B1.0 to the IATA SGHA of January 2018, effective 25 January 2026
for three years. Pos Aviation bills the ground handling invoice. All amounts in MYR, Peninsular Malaysia rates.

How each clause is held:
- Paragraph 1.1 (a): turnaround A319/A320, 2,350 for the first 7 flights of a week and 2,300 from the 8th. Two
  services; the station records the one that applied.
- Paragraph 1.1 (b): cargo warehouse and mail handling, 0.12 per kg of the flight's inbound and outbound tonnage
  (commercial cargo only). Filled in from the flight's cargo in and out.
- Paragraph 1.2.2: off-schedule fee, 8%, 15% or 35% of the turnaround charge, as percentage lines.
- Paragraph 1.3: cancellation fee, 15% or 50% of the turnaround charge; paragraphs 1.4 and 1.5: technical landing
  or return to ramp without a change of load, 50%. Held as fixed amounts worked out on 2,350.
- Paragraph 1.6: equipment on standby but not used is charged 50% of its rate: type the amount on that flight.
- Appendices 1 to 3: additional services on request. "Per hour usage and subsequent hour thereof" is rounded up to
  whole hours; "per hour usage (Min)" has a one-hour minimum.
- Cost-plus items (deep cleaning, third-party escort, material, tooling, disbursements) are on quotation.
- Not charges to the airline, so not held: the 10% commission on ancillary and excess baggage sales, cargo terminal
  charges under TACT (paid by freight agents).
- Taxes are excluded from all amounts (paragraph 6.3); none is set.

The payment account on page 24 is deliberately not stored. Loaded as DRAFT rates for a second person to approve.
"""
from datetime import date

from sqlalchemy.orm import Session

from . import _table

CONTRACT_REF = "PASB-H9-SGHA-B1.0-2026"
VENDOR = ("POS", "Pos Aviation Sdn Bhd")
CURRENCY = "MYR"
START = date(2026, 1, 25)
END = date(2029, 1, 24)
PAYMENT_TERMS_DAYS = 30
INVOICE_KIND = "GROUND_HANDLING"
STATION_HINT = "KUL"
SOURCE = "Pos Aviation Annex B1.0"
NOTES = ("Annex B1.0 (SGHA Jan 2018), KUL, 25 Jan 2026 for 3 years; may be extended 1 year. Invoice every 30 days, payable in "
         "30 days; 1.5% a month on overdue amounts. No extra charge at night, weekends or holidays. Equipment on standby but "
         "not used: 50%. Disbursements: cost + 10% (para 3.1 words it as 'eight percent (10%)'; 2.1.4 says 8%). Taxes excluded. "
         "Charges may be adjusted if the minimum wage changes (60 days' notice).")

MOST_USED = "Ground handling invoice (POS)"
BAG_TAG = "Baggage tag (POS)"
SALES_CARGO = "Sales cargo (POS)"
TECH = "Technical landing (POS)"
CARGO = "Cargo"
PAX = "Passenger"
RAMP = "Ramp equipment"
AIRCRAFT = "Aircraft servicing"
MAN = "Manpower"
CARGO_OTHER = "Other cargo charges"
NB = "A319,A320"
TURNS = "POS_TURN,POS_TURN_8"
HOUR_UP = "per hour or part"
HOUR_MIN = "per hour (minimum one hour)"


INVOICE_ONLY = "rate taken from Pos Aviation's invoice; not priced in Annex B1.0"


def r(amount):
    return [(amount, None, END, None, None)]


SERVICES = [
    ("POS_TURN", "para 1.1 (a)", "Ground handling, turnaround A319/A320 (1 to 7 flights a week)", "per turnaround", MOST_USED, NB, r("2350"), {}),
    ("POS_TURN_8", "para 1.1 (a)", "Ground handling, turnaround A319/A320 (8th flight of the week onwards)", "per turnaround", MOST_USED, NB, r("2300"), {}),
    ("POS_CARGO", "para 1.1 (b)", "Cargo handling fee (warehouse and mail, inbound and outbound)", "per kg", CARGO, None, r("0.12"),
     {"note": "commercial cargo only, not company material"}),
    ("POS_TECH_LANDING", "para 1.4, 1.5", "Technical landing (50% of the turnaround rate)", "per landing", TECH, NB, r("1175"),
     {"note": "50% of 2,350"}),
    ("POS_OFFSCHED_1H", "para 1.2.2", "Off-schedule surcharge, 1 hour (8% of the turnaround charge)", "per flight", MOST_USED, None, [], {"percent": ("8", TURNS)}),
    ("POS_OFFSCHED_2_4H", "para 1.2.2", "Off-schedule fee, 2 to 4 hours (15% of the turnaround charge)", "per flight", MOST_USED, None, [], {"percent": ("15", TURNS)}),
    ("POS_OFFSCHED_4H", "para 1.2.2", "Off-schedule fee, more than 4 hours (35% of the turnaround charge)", "per flight", MOST_USED, None, [], {"percent": ("35", TURNS)}),
    ("POS_CANCEL_2_4H", "para 1.3.1", "Cancellation fee, notice of 2 to 4 hours before STA (15%)", "per cancelled flight", MOST_USED, None, r("352.50"), {"note": "15% of 2,350"}),
    ("POS_CANCEL_2H", "para 1.3.1", "Cancellation fee, notice of less than 2 hours before STA (50%)", "per cancelled flight", MOST_USED, None, r("1175"), {"note": "50% of 2,350"}),
    # On Pos Aviation's invoice but not priced in Annex B1.0: held at the invoice's rate, flagged to be confirmed.
    ("POS_MEET_ASSIST", "invoice", "Meet and assist", "per service (as invoiced)", MOST_USED, None, r("110"), {"unclear": INVOICE_ONLY}),
    ("POS_CSO_EDIT", "invoice", "CSO editing", "per service (as invoiced)", MOST_USED, None, r("220"), {"unclear": INVOICE_ONLY}),
    ("POS_ADDL_PSO", "invoice", "Additional PSO", "per service (as invoiced)", MOST_USED, None, r("110"), {"unclear": INVOICE_ONLY}),
    ("POS_INAD", "invoice", "INAD handling", "per passenger (as invoiced)", MOST_USED, None, r("110"),
     {"unclear": INVOICE_ONLY + "; Annex B1.0 2.1.3 says NTL handling is inclusive, meals 25"}),
    ("POS_DELAY_8", "invoice", "Additional delay (8%)", "per unit (as invoiced)", MOST_USED, None, r("8.80"),
     {"unclear": INVOICE_ONLY + "; 8.80 is 8% of 110"}),
    ("POS_DELAY_15", "invoice", "Additional delay (15%)", "per unit (as invoiced)", MOST_USED, None, r("16.50"),
     {"unclear": INVOICE_ONLY + "; 16.50 is 15% of 110"}),
    ("POS_SALES_CARGO", "invoice", "Sales-cargo fee", "per unit (as invoiced)", SALES_CARGO, None, r("15"), {"unclear": INVOICE_ONLY}),
    # Paragraph 1.1 (c) and Annex A remarks
    ("POS_BAG_STORAGE", "para 1.1 (c) 2.1.5", "Baggage storage beyond 7 days", "per bag per day", PAX, None, r("50"), {}),
    ("POS_BAG_TAG", "para 1.1 (c) 2.2.6", "Baggage tag", "per tag", BAG_TAG, None, r("0.60"), {}),
    ("POS_BOARDING_PASS", "para 1.1 (c) 2.2.10", "Boarding pass", "per pass", PAX, None, r("0.60"), {}),
    ("POS_NTL_MEAL", "para 1.1 (c) 2.1.3", "Inadmissible / not to land (NTL) handling: meals", "per meal", PAX, None, r("25"), {"note": "handling fee inclusive"}),
    ("POS_BAG_TRACE", "Annex A 2.3.4 (3)", "Baggage tracing follow-up beyond 7 days", "per report per day", PAX, None, r("50"), {}),
    ("POS_WHEELCHAIR", "Appendix 1 no. 11", "WHCR, wheelchair (one included per turnaround)", "per service", MOST_USED, None, r("70"), {}),
    ("POS_IPL", "Appendix 1 no. 12", "Invalid passenger lift (IPL)", "per usage", PAX, None, r("500"), {}),
    ("POS_AIRFIELD_BUS", "Appendix 1 no. 2", "Airfield bus (20-seater)", "per trip per bus", PAX, None, r("400"), {}),
    # Appendix 1: equipment
    ("POS_STAIRS_NB", "Appendix 1 no. 1", "Passenger boarding stairs, narrow body", "per unit " + HOUR_UP, RAMP, None, r("200"), {"up": True}),
    ("POS_STAIRS_WB", "Appendix 1 no. 1", "Passenger boarding stairs, wide body", "per unit " + HOUR_UP, RAMP, None, r("250"), {"up": True}),
    ("POS_HILOADER_LD", "Appendix 1 no. 3", "High loader, lower deck", HOUR_UP, RAMP, None, r("610"), {"up": True}),
    ("POS_HILOADER_MD", "Appendix 1 no. 3", "High loader, main deck", HOUR_UP, RAMP, None, r("1100"), {"up": True}),
    ("POS_CPT", "Appendix 1 no. 4", "Container pallet transporter", HOUR_UP, RAMP, None, r("350"), {"up": True}),
    ("POS_BELTLOADER", "Appendix 1 no. 5", "Beltloader", HOUR_UP, RAMP, None, r("200"), {"up": True}),
    ("POS_TRACTOR", "Appendix 1 no. 6", "Baggage/freight tractor", HOUR_UP, RAMP, None, r("200"), {"up": True}),
    ("POS_FORKLIFT_3T", "Appendix 1 no. 7", "Forklift 3 tons", HOUR_UP, RAMP, None, r("180"), {"up": True}),
    ("POS_FORKLIFT_4T", "Appendix 1 no. 8", "Forklift 4 tons and above (outside vendor)", HOUR_UP, RAMP, None, r("850"), {"up": True}),
    ("POS_TROLLEY", "Appendix 1 no. 9", "Trolleys", "per hour per unit", RAMP, None, r("70"), {}),
    ("POS_DOLLY_10", "Appendix 1 no. 9", "10 ft dollies", "per hour per unit", RAMP, None, r("70"), {}),
    ("POS_DOLLY_20", "Appendix 1 no. 9", "20 ft dollies", "per hour per unit", RAMP, None, r("250"), {}),
    ("POS_MANHOUR", "Appendix 1 no. 10", "Man-hour, passenger and aircraft handling, normal", "per man-hour", MAN, None, r("110"), {}),
    ("POS_MANHOUR_OT15", "Appendix 1 no. 10", "Man-hour, overtime at 1.5 times", "per man-hour", MAN, None, r("165"), {}),
    ("POS_MANHOUR_OT2", "Appendix 1 no. 10", "Man-hour, overtime at double time", "per man-hour", MAN, None, r("220"), {}),
    ("POS_AIC_NB", "Appendix 1 no. 13", "Aircraft interior cleaning, narrow body", "per flight (transit)", AIRCRAFT, None, r("400"), {}),
    ("POS_AIC_WB", "Appendix 1 no. 13", "Aircraft interior cleaning, wide body", "per flight (transit)", AIRCRAFT, None, r("700"), {}),
    ("POS_RUBBISH", "Appendix 1 no. 13", "Rubbish disposal", "per flight (transit)", AIRCRAFT, None, r("100"), {}),
    ("POS_DEEP_CLEAN_PREV", "Appendix 1 no. 14", "Deep cleaning disinfection, preventive (cost + 10%)", "per flight", AIRCRAFT, None, r(None), {}),
    ("POS_DEEP_CLEAN_CASE", "Appendix 1 no. 14", "Deep cleaning disinfection, suspected or confirmed case (cost + 30%)", "per flight", AIRCRAFT, None, r(None), {}),
    # Appendix 3: engineering and ramp services
    ("POS_GPU", "Appendix 3 no. 1", "Ground power unit", HOUR_MIN, AIRCRAFT, None, r("430"), {"min": "1"}),
    ("POS_ASU", "Appendix 3 no. 2", "Air starter unit", "per aircraft start", AIRCRAFT, None, r("516"), {}),
    ("POS_ACU", "Appendix 3 no. 3", "Air conditioning unit", HOUR_MIN, AIRCRAFT, None, r("473"), {"min": "1"}),
    ("POS_PUSHBACK_NB", "Appendix 3 no. 4", "Aircraft pushback, ad hoc, narrow body (one push included per flight)", "per pushback", AIRCRAFT, None, r("473"), {}),
    ("POS_PUSHBACK_WB", "Appendix 3 no. 4", "Aircraft pushback, ad hoc, wide body", "per pushback", AIRCRAFT, None, r("559"), {}),
    ("POS_TOW_NB", "Appendix 3 no. 5", "Aircraft towing, narrow body", "per towing (point A to point B)", AIRCRAFT, None, r("473"), {}),
    ("POS_TOW_WB", "Appendix 3 no. 5", "Aircraft towing, wide body", "per towing (point A to point B)", AIRCRAFT, None, r("688"), {}),
    ("POS_LAV_NB", "Appendix 3 no. 6", "Lavatory servicing, narrow body (one included per turnaround)", "per service", AIRCRAFT, None, r("240"), {}),
    ("POS_LAV_WB", "Appendix 3 no. 6", "Lavatory servicing, wide body", "per service", AIRCRAFT, None, r("387"), {}),
    ("POS_WATER_NB", "Appendix 3 no. 7", "Water servicing, narrow body (one included per turnaround)", "per service", AIRCRAFT, None, r("240"), {}),
    ("POS_WATER_WB", "Appendix 3 no. 7", "Water servicing, wide body", "per service", AIRCRAFT, None, r("344"), {}),
    ("POS_HILIFT", "Appendix 3 no. 11", "Hi lift platform", HOUR_MIN, AIRCRAFT, None, r("387"), {"min": "1"}),
    ("POS_SCISSOR_LIFT", "Appendix 3 no. 12", "Scissor lift, truck mounted", HOUR_MIN, AIRCRAFT, None, r("344"), {"min": "1"}),
    ("POS_BOOM_LIFT", "Appendix 3 no. 13", "Boom lift, truck mounted (cherry picker)", HOUR_MIN, AIRCRAFT, None, r("946"), {"min": "1"}),
    ("POS_AXLE_JACK", "Appendix 3 no. 15", "Axle jacks for wheel change (ad hoc)", HOUR_MIN, AIRCRAFT, None, r("270"), {"min": "1"}),
    ("POS_TAIL_STAND", "Appendix 3 no. 16", "Freighter tail stand (ad hoc)", HOUR_MIN, AIRCRAFT, None, r("688"), {"min": "1"}),
    ("POS_WING_WALKER", "Appendix 3 no. 21", "Wing walker (2 technicians)", "per service", AIRCRAFT, None, r("200"), {}),
    ("POS_TECHNICIAN", "Appendix 3 no. 23", "Man-hour, technician/operator", "per man-hour", MAN, None, r("151"), {}),
    ("POS_MARSHALLING", "Appendix 3 no. 23", "Marshalling (one included per turnaround when the docking system is unavailable)", "per service", AIRCRAFT, None, r("151"), {}),
    ("POS_WAREHOUSE", "Appendix 3 no. 24", "Warehouse storage, temperature and humidity controlled (ad hoc)", "per square metre per month (minimum 5)", AIRCRAFT, None, r("1290"), {"min": "5"}),
    ("POS_MATERIAL", "Appendix 3 no. 25", "Material surcharge (cost + 15% admin charge)", "at cost", AIRCRAFT, None, r(None), {}),
    ("POS_TOOLING", "Appendix 3 no. 26", "General tooling/equipment loan (loan amount + 15%)", "at cost", AIRCRAFT, None, r(None), {}),
    ("POS_DISBURSEMENT", "para 3.1", "Disbursement on the carrier's behalf (cost + 10%)", "at cost", MAN, None, r(None), {}),
    # Appendix 2: cargo
    ("POS_TRUCK_HANDLING", "Appendix 2 no. 1", "Truck handling fee, loading and unloading (minimum MYR 150 a flight)", "per kg", CARGO_OTHER, None, r("0.15"), {"min": "1000"}),
    ("POS_WEIGHT_VERIF", "Appendix 2 other 1", "Weight verification fee (inbound shipments)", "per AWB", CARGO_OTHER, None, r("10"), {}),
    ("POS_DAMAGE_REPORT", "Appendix 2 other 3", "Damage report for claims processing", "per AWB", CARGO_OTHER, None, r("5"), {}),
    ("POS_PLASTIC_SHEET", "Appendix 2 other 4", "Plastic sheets", "per sheet, actual quantity used", CARGO_OTHER, None, r("15"), {}),
    ("POS_CARGO_ESCORT", "Appendix 2 other 5", "Security escort to/from aircraft, general cargo", "per security personnel per one way trip", CARGO_OTHER, None, r("150"), {}),
    ("POS_CARGO_ESCORT_3P", "Appendix 2 other 5", "Security escort by a third party (cost + 25%)", "at cost", CARGO_OTHER, None, r(None), {}),
    ("POS_ULD_STORAGE", "Appendix 2 other 6", "Empty ULD storage, 48th to 168th hour after arrival", "per ULD", CARGO_OTHER, None, r("50"), {}),
    ("POS_ULD_STORAGE_168", "Appendix 2 other 6", "Empty ULD storage, after the 168th hour", "per ULD (period not stated)", CARGO_OTHER, None, r("10"),
     {"unclear": "the agreement says 'per or part hours thereof' without the length of the period"}),
    ("POS_TRANSHIP_STORE", "Appendix 2 other 7", "Cargo transhipment storage, 48th to 168th hour after arrival", "per kg", CARGO_OTHER, None, r("0.30"), {}),
    ("POS_TRANSHIP_STORE_168", "Appendix 2 other 7", "Cargo transhipment storage, after the 168th hour", "per kg (period not stated)", CARGO_OTHER, None, r("0.75"),
     {"unclear": "the agreement says 'per or part hours thereof' without the length of the period"}),
    ("POS_SITATEX", "Appendix 2 other 9", "Sitatex cost, FWB/FFM/FHL message", "per AWB", CARGO_OTHER, None, r("2"), {}),
    ("POS_XRAY_LOOSE", "Appendix 2 other 10", "Transhipment security screening (X-ray), loose cargo (minimum MYR 25)", "per kg", CARGO_OTHER, None, r("0.20"), {"min": "125"}),
    ("POS_XRAY_INTACT", "Appendix 2 other 10", "Transhipment security screening (X-ray), intact cargo (minimum MYR 25)", "per kg", CARGO_OTHER, None, r("0.22"), {"min": "113.64"}),
    ("POS_XRAY_CAAM", "Appendix 2 other 10", "CAAM authority fee on screened transhipment cargo", "per kg", CARGO_OTHER, None, r("0.02"), {}),
]

# Charged on every flight: already on every new Kuala Lumpur flight at quantity 0 (cargo is filled in from the flight).
# The lines of Pos Aviation's invoices for Kuala Lumpur, in their order: already on every new Kuala Lumpur flight at
# quantity 0 (cargo is filled in from the flight's cargo in and out).
PRESELECTED = ["POS_TURN", "POS_TURN_8", "POS_OFFSCHED_1H", "POS_MEET_ASSIST", "POS_CSO_EDIT", "POS_ADDL_PSO", "POS_INAD",
               "POS_DELAY_8", "POS_DELAY_15", "POS_WHEELCHAIR", "POS_BAG_TAG", "POS_CARGO", "POS_SALES_CARGO", "POS_TECH_LANDING"]


def apply_order(db: Session) -> None:
    _table.apply_order(db, SERVICES, PRESELECTED, 70, 80)


def upgrade(db: Session, contract, entered_by) -> list[str]:
    """Add services that were not in the first load (the invoice's own lines), as drafts, and the invoice's order."""
    return _table.add_missing(db, __import__(__name__, fromlist=["x"]), contract, entered_by)


def summary() -> dict:
    return {"title": "Kuala Lumpur, Pos Aviation", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": END.isoformat(), "services": len(SERVICES),
            "rates": _table.count_rates(SERVICES), "unclear": sum(1 for s in SERVICES if s[7].get("unclear"))}


def load(db, station, entered_by, demo: bool = False):
    return _table.load(db, __import__(__name__, fromlist=["x"]), station, entered_by, demo)
