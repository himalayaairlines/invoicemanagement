"""Nepal Airlines Corporation (NAC): Appendix 1 to the SGHA, as amended by Side Letter No. 2 to
Himalaya Airlines Pvt Ltd, valid from 1 November 2022 for Tribhuvan International Airport (KTM),
Gautam Buddha International Airport, Bhairahawa (BWA) and Pokhara International Airport (PKR).

Transcribed from the signed scan, pages 10 to 13 ("Additional Charges (Subject to Availability)":
requested items/services, and requested items/services for technical/engineering support).
All charges in USD. On pages 10 and 11 the rates are given for the aircraft category MTOW
50,000-100,000 kg (A319/A320/A321); no other category is priced, so no MTOW band is set.

"Per hour or part there of" is loaded as per hour with part of an hour counted as a whole hour.
Lines printed with "-" or without a figure are loaded as "on quotation" (no fixed rate), so they can
still be recorded and verified. Two figures are hard to read in the scan and are marked UNCLEAR in
their source note (items 33 and 34). The contract team checks every rate against the signed copy;
a second person then approves the drafts.

Loading on a station that already has an NAC contract in force (such as the KTM station list from
the charge note) adds these services to that contract; four charge-note services that are the same
item (high loader, baggage conveyor/belt loader, potable water, unskilled manpower) take the
Appendix 1 rate. Otherwise a new contract NAC-SGHA-<station> is created.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..models import Contract, RateAdjustment, RateVersion, ServiceType, Station, User, Vendor

TITLE = "NAC services: basic handling, cargo and Appendix 1 (Side Letter 2)"
CONTRACT_REF = "NAC-SGHA"           # prefix; the contract created is NAC-SGHA-<station code>
VENDOR = ("NAC", "Nepal Airlines Corporation")
CURRENCY = "USD"
STATION_HINT = "KTM, BWA or PKR"
START = date(2022, 11, 1)
SOURCE = "NAC SGHA App. 1 (Side Letter 2, 1 Nov 2022)"
NOTES = ("Nepal Airlines Corporation SGHA, Appendix 1 as per Side Letter No. 2, valid from 1 Nov 2022 for KTM, "
         "BWA and PKR. Requested items/services, charges in USD, aircraft category MTOW 50,000-100,000 kg.")

HOUR = "per hour or part thereof"
EQUIP = "NAC equipment (App. 1)"
STAFF = "NAC manpower and transport (App. 1)"
PAX = "NAC passengers and cargo (App. 1)"
AIRCRAFT = "NAC aircraft services (App. 1)"
TECH = "NAC technical support (App. 1)"

MAIN = "Basic handling (NAC invoice)"
CARGO = "Cargo (NAC invoice)"
MOST_USED = "Extra services (NAC invoice)"

# (code, item, service, unit, category, rate or None = on quotation, part-hour rounds up, note)
SERVICES: list[tuple[str, str, str, str, str, str | None, bool, str]] = [
    # Basic handling (side letter): the main charge per turnaround, with the adjustments below
    ("NAC_BASIC_HANDLING", "Side letter, basic handling", "Turnaround handling A319/A320 (per turn)", "per turn", MAIN, "2200", False,
     "Basic handling, aircraft MTOW 50,000-100,000 kg; adjustments apply to this rate"),
    # Cargo handling (side letter 1.18.1), per kg; general and perishable are the ones mostly used
    ("NAC_CARGO_GENERAL", "Side letter 1.18.1", "Cargo handling, general", "per kg", CARGO, "0.06", False, ""),
    ("NAC_CARGO_PERISHABLE", "Side letter 1.18.1", "Cargo handling, perishable", "per kg", CARGO, "0.07", False, ""),
    ("NAC_CARGO_VALUABLE", "Side letter 1.18.1", "Cargo handling, valuable", "per kg", CARGO, "0.08", False, ""),
    ("NAC_CARGO_DG", "Side letter 1.18.1", "Cargo handling, dangerous goods", "per kg", CARGO, "0.10", False, ""),
    ("NAC_CARGO_HUMAN_REMAINS", "Side letter 1.18.1", "Cargo handling, human remains (no charge)", "per kg", CARGO, "0", False,
     "No charge"),
    # On the NAC invoice but not in Appendix 1
    ("NAC_SF_BOOTH", "NAC invoice", "SF booth", "per unit", MOST_USED, "25", False,
     "Rate as invoiced by NAC (invoice 15-21 Oct 2026); not in Appendix 1"),
    ("NAC_SECURITY_PERSONNEL", "NAC invoice", "Security certified personnel", "per unit", MOST_USED, "50", False,
     "Rate as invoiced by NAC; not in Appendix 1"),
    # Page 10: requested items/services
    ("NAC_ASU_SINGLE", "1(a)", "Air starter unit, single hose", HOUR, EQUIP, "110", True, ""),
    ("NAC_ASU_DOUBLE", "1(b)", "Air starter unit, double hose", HOUR, EQUIP, "180", True, ""),
    ("NAC_AXLE_JACK", "2", "Axle jack (60 tons)", HOUR, EQUIP, "35", True, ""),
    ("NAC_CHOCKS", "3", "Aircraft chocks", HOUR, EQUIP, "5", True, ""),
    ("NAC_BATTERY_CART", "4", "Battery cart for turbo prop", "per start", EQUIP, "35", False, ""),
    ("NAC_BAG_TRACTOR", "5", "Baggage tow tractor", HOUR, EQUIP, "85", True, ""),
    ("NAC_BAG_TROLLEY", "6", "Baggage trolley", HOUR, EQUIP, "20", True, ""),
    ("NAC_BELT_LOADER", "7", "Baggage conveyor belt (belt loader)", HOUR, EQUIP, "125", True, ""),
    ("NAC_CATERING_TRUCK", "8", "Catering truck", "per flight", EQUIP, "140", False, ""),
    ("NAC_ENGINE_CHANGE_TP", "9(a)", "Engine change equipment, turbo prop", "per engine change", EQUIP, "115", False, ""),
    ("NAC_FORKLIFT_10T", "10(a)", "Fork lift, 10 tons", HOUR, EQUIP, "130", True, ""),
    ("NAC_FORKLIFT_6T", "10(b)", "Fork lift, 6 tons", HOUR, EQUIP, "105", True, ""),
    ("NAC_FIRE_EXT", "11", "Fire extinguisher", HOUR, EQUIP, "30", True, ""),
    ("NAC_GPU_140", "12(a)", "Ground power unit, 140 KVA", HOUR, EQUIP, "180", True, ""),
    ("NAC_GPU_90", "12(b)", "Ground power unit, 90/100 KVA", HOUR, EQUIP, "115", True, ""),
    ("NAC_GPU_28V", "12(c)", "Ground power unit, 28 volts", HOUR, EQUIP, None, True, "No rate printed (-)"),
    ("NAC_HIGH_LOADER", "13", "High loader", HOUR, EQUIP, "300", True, ""),
    ("NAC_JACK_TP", "14", "Jack for turbo prop", HOUR, EQUIP, "30", True, ""),
    ("NAC_O2_N2_TROLLEY", "15", "Oxygen/nitrogen trolley", "per service", EQUIP, "85", False, ""),
    ("NAC_PAX_STEP", "16", "Passenger step, mobile", "per flight", EQUIP, "110", False, ""),
    ("NAC_PAX_STEP_CARPET", "17", "Passenger step with red carpet", "per flight", EQUIP, "130", False, ""),
    ("NAC_MAINT_PLATFORM", "18", "Maintenance platform/articulated boom (mark lift)", HOUR, EQUIP, "220", True, ""),
    ("NAC_SPECIAL_TOOLS", "19", "Special tools", "per piece", EQUIP, "40", False, ""),
    ("NAC_TOILET_TRUCK", "20", "Toilet truck (one service included in basic handling)", "per flight", EQUIP, "100", False,
     "One service per flight is included in basic handling"),
    ("NAC_POTABLE_WATER", "21", "Potable water truck", "per flight", EQUIP, "90", False, ""),
    ("NAC_TRESTLE_BIG", "22", "Trestle (big)", HOUR, EQUIP, "27", True, ""),
    ("NAC_TRANSPORTER", "23", "Transporter", HOUR, EQUIP, "240", True, ""),
    ("NAC_WHEEL_DOLLIES", "24", "Wheel change dollies", HOUR, EQUIP, "30", True, ""),
    ("NAC_PUSHBACK_EXTRA", "25", "Push back (additional push back)", "per push", EQUIP, "270", False, ""),
    # Page 11
    ("NAC_TOW", "26", "Tow within airport area", "per tow", EQUIP, "250", False, ""),
    ("NAC_MP_HIGH_SKILLED", "27(a)", "Manpower, highly skilled (AME and equivalent)", HOUR, STAFF, "60", True, ""),
    ("NAC_MP_SKILLED", "27(b)", "Manpower, skilled (supervisor, technical officer, technician)", HOUR, STAFF, "40", True, ""),
    ("NAC_MP_SEMI_SKILLED", "27(c)", "Manpower, semi-skilled (helper)", HOUR, STAFF, "20", True, ""),
    ("NAC_MANPOWER", "27(d)", "Manpower, unskilled (labour, loader)", "per person per hour or part thereof", STAFF, "10", True, ""),
    ("NAC_RAMP_TRANSPORT", "28", "Ramp transportation", "unit not stated in Appendix 1", STAFF, "130", False,
     "Unit not printed"),
    ("NAC_PALLET_DOLLIES", "29", "Pallet dollies", HOUR, EQUIP, "35", True, ""),
    ("NAC_CONTAINER_DOLLIES", "30", "Container dollies", HOUR, EQUIP, "30", True, ""),
    ("NAC_TOW_BAR", "31", "Tow bar", "unit not stated in Appendix 1", EQUIP, "60", False, "Unit not printed"),
    ("NAC_GPU_LOAD_BANK", "32", "GPU load bank", HOUR, EQUIP, "45", True, ""),
    ("NAC_PALLET_BUILD", "33", "Pallet/igloo build/break down, max 7 tons", "per pallet", PAX, "10", False,
     "UNCLEAR: the scan shows 10 and a second figure 2 for this item; check the signed copy"),
    ("NAC_CONTAINER_BUILD", "34", "Cargo container build/break down", "per container", PAX, "2", False,
     "UNCLEAR: figure hard to read in the scan (2); check the signed copy"),
    ("NAC_ACU_65", "35(a)", "Air-conditioned unit (ACU), 65 ton", HOUR, EQUIP, "75", True, ""),
    ("NAC_ACU_130", "35(b)", "Air-conditioned unit (ACU), 130 ton", HOUR, EQUIP, "150", True, ""),
    ("NAC_TOWBARLESS_PUSH", "36", "Tow bar less push back tractor", "per push", EQUIP, "320", False, ""),
    ("NAC_AMBULIFT", "37", "Ambulift", "per flight", PAX, "70", False, ""),
    ("NAC_FRISKING_BOOTH", "38", "Towing of security frisking booths", "per flight", EQUIP, "25", False, ""),
    ("NAC_ODD_SIZE", "39", "Odd size baggage/cargo handling, more than 80 kg (in addition to the applicable charge)",
     "per kg", PAX, "0.06", False, ""),
    ("NAC_BUS_SMALL", "40(a)", "Additional ramp transportation, small bus", "per trip", STAFF, "40", False, ""),
    ("NAC_BUS_LARGE", "40(b)", "Additional ramp transportation, large bus", "per trip", STAFF, "90", False, ""),
    ("NAC_VIP_COACH_SMALL", "40(c)", "Additional ramp transportation, small VIP/CIP coach", "per trip", STAFF, "50", False, ""),
    ("NAC_VIP_COACH_LARGE", "40(d)", "Additional ramp transportation, large VIP/CIP coach", "per trip", STAFF, "100", False, ""),
    ("NAC_OFFLOAD_CARGO_REMAKE", "41(a)", "Off-loaded cargo (import/export), re-makeup/breakup", "per kg", PAX, None, False,
     "Charged as new handling"),
    ("NAC_OFFLOAD_CARGO", "41(b)", "Off-loaded cargo (import/export), without makeup/breakup", "per kg", PAX, None, False,
     "25% of the applicable cargo rate per kg"),
    ("NAC_OFFLOAD_PAX", "42", "Offload passenger", "per passenger", PAX, "20", False, ""),
    ("NAC_OFFLOAD_BAG", "43", "Offload baggage", "per baggage", PAX, "10", False, ""),
    ("NAC_BAG_STORAGE_1M", "44(a)", "Missing/unclaimed baggage storage and handling, up to 1 month", "per item tag", PAX, "0",
     False, "Free of charge with comprehensive handling"),
    ("NAC_BAG_STORAGE", "44(b)", "Missing/unclaimed baggage storage and handling, beyond 1 month", "per item tag per month",
     PAX, "10", False, ""),
    ("NAC_DISINFECTION", "45", "Disinfection (on request)", "per flight", AIRCRAFT, "200", False, ""),
    ("NAC_CRS", "46", "Aircraft line maintenance/CRS/transit certification (subject to authorization)", "per flight",
     AIRCRAFT, "250", False, ""),
    # Page 12
    ("NAC_WCHR", "47", "Wheel chair (2 WCHR per flight included)", "per passenger", PAX, "20", False,
     "Two WCHR per flight are included"),
    ("NAC_UMNR", "48", "Unaccompanied minor", "per passenger", PAX, "40", False, ""),
    ("NAC_WCHC", "49", "WCHC", "per passenger", PAX, "25", False, ""),
    ("NAC_STCR", "50", "STCR (stretcher)", "per passenger", PAX, "70", False, ""),
    ("NAC_DCS_STATIONERY", "51", "DCS stationery", "per flight", PAX, "80", False, ""),
    ("NAC_RAMP_TECH", "52", "Ramp technical handling/marshalling and headset", "per handling", AIRCRAFT, "120", False, ""),
    ("NAC_HANGAR_HOUR", "53", "Hangar charge, per hour", HOUR, AIRCRAFT, "70", True, ""),
    ("NAC_HANGAR_DAY", "53", "Hangar charge, per day", "per day or part thereof (hourly up to 7 hours)", AIRCRAFT, "600",
     True, "Add the hourly charge up to 7 hours of continuous use"),
    ("NAC_HANGAR_WEEK", "53", "Hangar charge, per week", "per week or part thereof (daily up to the 6th day)", AIRCRAFT,
     "3000", True, "Add the daily charge up to the 6th day of continuous use"),
    ("NAC_CLEAN_TACC", "54(a)", "Aircraft cleaning, TACC service (one service included in basic handling)", "per cleaning",
     AIRCRAFT, "250", False, "One service is included in basic handling"),
    ("NAC_CLEAN_ATCC", "54(b)", "Aircraft cleaning, ATCC service", "per cleaning", AIRCRAFT, "1500", False, ""),
    ("NAC_CLEAN_AEFC", "54(c)", "Aircraft cleaning, AEFC service", "per cleaning", AIRCRAFT, "800", False, ""),
    # Pages 12-13: technical/engineering support
    ("NAC_T_O2_BOTTLE", "T A1", "Oxygen bottle refilling (in workshop)", "per refilling", TECH, "200", False, ""),
    ("NAC_T_O2_BIG", "T A2", "Oxygen (big) refilling (in workshop)", "per refilling", TECH, "20", False, ""),
    ("NAC_T_TRESTLE_SMALL", "T A3", "Trestle (small), non jet", HOUR, TECH, "150", True, ""),
    ("NAC_T_MAIN_JACK", "T A4", "Main jack (B-757)", HOUR, TECH, "10", True, ""),
    ("NAC_T_SCREW_JACK", "T A5", "Screw jack, mechanical", HOUR, TECH, "50", True, ""),
    ("NAC_T_JACK_DHC6", "T A6", "Jack (DHC-6)", HOUR, TECH, "20", True, ""),
    ("NAC_T_CRANE_1T", "T A7", "Crane (small, one ton)", HOUR, TECH, "15", True, ""),
    ("NAC_T_CRANE_5T", "T A8", "Crane (medium, five ton)", HOUR, TECH, "25", True, ""),
    ("NAC_T_CRANE_10T", "T A9", "Crane (ten ton)", HOUR, TECH, "25", True, ""),
    ("NAC_T_COMPRESSED_AIR", "T A10", "Compressed air", HOUR, TECH, "20", True, ""),
    ("NAC_T_SVC_BATTERY", "T B1", "Servicing, aircraft battery", "per service", TECH, "75", False, ""),
    ("NAC_T_SVC_BRAKE", "T B2", "Servicing, brake (DHC-6)", "per service", TECH, "100", False, ""),
    ("NAC_T_WASH_DHC6", "T C1", "External washing, up to DHC-6/equivalent", "per wash", TECH, "150", False, ""),
    ("NAC_T_WASH_HS748", "T C2", "External washing, HS-748/equivalent", "per wash", TECH, "200", False, ""),
    ("NAC_T_WASH_NB", "T C3", "External washing, jet narrow body/equivalent", "per wash", TECH, "250", False, ""),
    ("NAC_T_WASH_WB", "T C4", "External washing, jet wide body/equivalent", "per wash", TECH, "300", False, ""),
    ("NAC_T_NDT_DYE", "T D1", "NDT inspection (in shop), dye penetrant", "per inspection", TECH, "150", False, ""),
    ("NAC_T_NDT_MAG", "T D2", "NDT inspection (in shop), magnetic particle", "per inspection", TECH, "175", False, ""),
    ("NAC_T_NDT_EDDY", "T D3", "NDT inspection (in shop), eddy current", "per inspection", TECH, "200", False, ""),
    ("NAC_T_WEIGH_DHC6", "T E1", "Aircraft weighing, DHC-6/equivalent", "per aircraft weighing", TECH, "500", False, ""),
    ("NAC_T_WEIGH_HS748", "T E2", "Aircraft weighing, HS-748 equivalent", "per aircraft weighing", TECH, "750", False, ""),
    ("NAC_T_WEIGH_HELI", "T E3", "Helicopter weighing", "per helicopter weighing", TECH, "600", False, ""),
    ("NAC_T_CAL_VOLT", "T F1", "Calibration, voltmeter", "per calibration", TECH, None, False, "No rate printed (-)"),
    ("NAC_T_CAL_AMP", "T F2", "Calibration, ammeter", "per calibration", TECH, None, False, "No rate printed (-)"),
    ("NAC_T_CAL_MULTI", "T F3", "Calibration, multimeter", "per calibration", TECH, None, False, "No rate printed (-)"),
    ("NAC_T_CAL_TORQUE", "T F4", "Calibration, torque wrench", "per calibration", TECH, None, False, "No rate printed (-)"),
    ("NAC_T_LATHE", "T F5", "Lathe work", HOUR, TECH, "50", True, ""),
    ("NAC_T_WELDING", "T F6", "Aircraft welding", HOUR, TECH, "50", True, ""),
    ("NAC_T_BOROSCOPE", "T G1", "Special tools, boroscope", HOUR, TECH, "110", True, ""),
    ("NAC_T_TEST_EQUIP", "T G2", "Special tools, test equipment", HOUR, TECH, "100", True, ""),
    ("NAC_T_PROP_CHANGE", "T G3", "Special tools, prop change tool set", HOUR, TECH, "150", True, ""),
    ("NAC_T_PROP_ASSY", "T G4", "Special tools, prop assembly tool set", HOUR, TECH, "250", True, ""),
    ("NAC_T_ENGINE_TOOLS", "T G5", "Special tools, engine tool set", HOUR, TECH, "300", True, ""),
    ("NAC_T_BATT_TOPUP", "T H(a)", "Battery servicing, topping up, charging and water leveling", "per service", TECH, "60", False, ""),
    ("NAC_T_BATT_CAPACITY", "T H(b)", "Battery servicing, capacity test (deep cycle charging, discharging, water leveling)",
     "per service", TECH, "75", False, ""),
    ("NAC_T_BATT_OVERHAUL", "T H(c)", "Battery servicing, overhaul (capacity test and leveling all parts)", "per service",
     TECH, "100", False, ""),
]


# The services on NAC's invoice, shown first in the station's list (in this order) after the main charge and cargo.
MOST_USED_ORDER = [   # as on NAC's invoice of 15-21 Oct 2026
    "NAC_WCHR", "NAC_TOW", "NAC_PUSHBACK_EXTRA", "NAC_TRESTLE_BIG", "NAC_TOW_BAR", "NAC_OFFLOAD_BAG", "NAC_AMBULIFT",
    "NAC_POTABLE_WATER", "NAC_FORKLIFT_10T", "NAC_RAMP_TRANSPORT", "NAC_TOILET_TRUCK", "NAC_SF_BOOTH",
    "NAC_SECURITY_PERSONNEL", "NAC_MP_SKILLED", "NAC_PAX_STEP", "NAC_MP_SEMI_SKILLED",
]
# Already on every new Kathmandu flight (quantity 0), so the station only enters the quantities;
# a line can be removed, and any other service can be added.
PRESELECTED = {"NAC_BASIC_HANDLING", "NAC_CARGO_GENERAL", "NAC_CARGO_VALUABLE", "NAC_CARGO_DG", "NAC_CARGO_PERISHABLE",
               *MOST_USED_ORDER}
BASIC_ORDER = ["NAC_BASIC_HANDLING"]
# Weight categories once listed from the invoice; only the A319/A320 turnaround is used, so these are taken off.
DROPPED = ["NAC_BH_MTOW_0_10T", "NAC_BH_MTOW_10_20T", "NAC_BH_MTOW_20_30T", "NAC_BH_MTOW_30_40T", "NAC_BH_MTOW_40_50T",
           "NAC_BH_MTOW_100_200T", "NAC_BH_MTOW_200_300T", "NAC_BH_MTOW_300T_UP"]
ADJUSTABLE = set(BASIC_ORDER)
CARGO_ORDER = ["NAC_CARGO_GENERAL", "NAC_CARGO_VALUABLE", "NAC_CARGO_DG", "NAC_CARGO_PERISHABLE", "NAC_CARGO_HUMAN_REMAINS"]

# Names as written on NAC's invoice, so the station finds them as they appear there.
INVOICE_NAMES = {
    "NAC_BASIC_HANDLING": "Turnaround handling A319/A320 (per turn)",
    "NAC_SF_BOOTH": "SF booth",
    "NAC_CARGO_GENERAL": "Cargo normal (general)", "NAC_CARGO_VALUABLE": "Cargo valuable",
    "NAC_CARGO_DG": "Cargo dangerous goods", "NAC_CARGO_PERISHABLE": "Cargo perishable",
    "NAC_CARGO_HUMAN_REMAINS": "Cargo human remains (no charge)",
    "NAC_AMBULIFT": "Ambulift", "NAC_OFFLOAD_BAG": "Baggage offload", "NAC_FORKLIFT_10T": "Fork lift 10 tons",
    "NAC_MP_SEMI_SKILLED": "Manpower semi-skilled", "NAC_MP_SKILLED": "Manpower skilled",
    "NAC_PAX_STEP": "Passenger step mobile", "NAC_POTABLE_WATER": "Potable water", "NAC_PUSHBACK_EXTRA": "Push back",
    "NAC_RAMP_TRANSPORT": "Ramp transportation", "NAC_SECURITY_PERSONNEL": "Security certified personnel",
    "NAC_TOILET_TRUCK": "Toilet truck", "NAC_TOW": "Tow within airport area", "NAC_TOW_BAR": "Towbar",
    "NAC_TRESTLE_BIG": "Trestle", "NAC_WCHR": "Wheel chair",
}


def apply_order_and_names(db: Session) -> None:
    """Main charge first, then cargo, then the invoice's services (with the invoice's names), then the rest."""
    for order, (code, _item, name, _unit, category, _rate, _round, _note) in enumerate(SERVICES, start=400):
        st = db.get(ServiceType, code)
        if st is None:
            continue
        override, sort = _order(code, order)
        st.category, st.sort_order, st.adjustable = override or category, sort, code in ADJUSTABLE
        st.name = INVOICE_NAMES.get(code, name)
        st.preselected = code in PRESELECTED
    db.flush()

# Adjustments to the basic handling rate (percent of the USD 2,200 base, added together; an ATB adds
# its percent of the adjusted rate). (code, label, percent, condition, active)
ADJUSTMENTS: list[tuple[str, str, str, str, bool]] = [
    ("INTL_NEPALI_REG", "International flight, Nepali-registered aircraft", "-10", "ALWAYS", True),
    ("CHARTER", "Non-scheduled / charter / ad-hoc flight", "30", "CHARTER", True),
    ("ONE_LEG_LOAD", "One-leg load (completely empty one way)", "-15", "ONE_LEG", True),
    ("VVIP", "Officially declared VVIP flight", "100", "VIP", True),
    ("PROMO_GBIA_PKR", "GBIA/PKR promotional period", "-50", "PROMO", True),
    ("ATB_NO_LOAD", "Air turn back without physical load change", "50", "ATB_NO_LOAD", True),
    ("ATB_LOAD", "Air turn back with physical load change (double handling)", "100", "ATB_LOAD", True),
]


def _order(code: str, default: int) -> tuple[str | None, int]:
    """(category override, sort order): main charge, then cargo, then the invoice's services, then the rest."""
    if code in BASIC_ORDER:
        return MAIN, 1 + BASIC_ORDER.index(code)
    if code in CARGO_ORDER:
        return CARGO, 15 + CARGO_ORDER.index(code)
    if code in MOST_USED_ORDER:
        return MOST_USED, 30 + MOST_USED_ORDER.index(code)
    return None, default


def summary() -> dict:
    return {"title": TITLE, "reference": f"{CONTRACT_REF}-<station>", "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": None, "services": len(SERVICES),
            "rates": sum(1 for s in SERVICES if s[5] is not None), "unclear": sum(1 for s in SERVICES if "UNCLEAR" in s[7]),
            "multi_station": True}


def loaded_stations(db: Session) -> list[str]:
    """Stations where this list is loaded (any rate taken from it)."""
    rows = db.execute(select(Station.code).join(Contract, Contract.station_id == Station.id)
                      .join(RateVersion, RateVersion.contract_id == Contract.id)
                      .where(RateVersion.source_note.like(f"{SOURCE}%")).distinct()).scalars().all()
    return sorted(rows)


def remove_dropped(db: Session, station: Station) -> list[str]:
    """Take the dropped services off the station's list: their draft rates go, approved ones are retired."""
    rates = list(db.execute(select(RateVersion).join(Contract, RateVersion.contract_id == Contract.id).where(
        Contract.station_id == station.id, RateVersion.service_code.in_(DROPPED), RateVersion.status != "RETIRED")).scalars())
    for r in rates:
        if r.status == "DRAFT":
            db.delete(r)
        else:
            r.status = "RETIRED"
    db.flush()
    return sorted({r.service_code for r in rates})


def missing_at(db: Session, station: Station) -> list[str]:
    """Services of this list that have no rate yet in the station's NAC contract (added in a later version)."""
    have = set(db.execute(select(RateVersion.service_code).join(Contract, RateVersion.contract_id == Contract.id).where(
        Contract.station_id == station.id, RateVersion.status != "RETIRED")).scalars())
    return [s[0] for s in SERVICES if s[0] not in have]


def load(db: Session, station: Station, entered_by: User, demo: bool = False, reload: bool = False) -> tuple[Contract, list[RateVersion], list[RateVersion]]:
    """Add the Appendix 1 services as DRAFT rates. Returns (contract, clear drafts, unclear drafts)."""
    if station.code in loaded_stations(db) and not reload:
        raise ValueError(f"NAC Appendix 1 is already loaded at {station.code}")
    vendor = db.execute(select(Vendor).where(Vendor.code == VENDOR[0])).scalar_one_or_none()
    if vendor is None:
        vendor = Vendor(code=VENDOR[0], name=VENDOR[1], is_demo=demo)
        db.add(vendor)
        db.flush()
    contract = db.execute(select(Contract).where(
        Contract.station_id == station.id, Contract.vendor_id == vendor.id, Contract.active.is_(True),
        Contract.currency == CURRENCY, or_(Contract.valid_to.is_(None), Contract.valid_to >= START))
        .order_by(Contract.valid_from)).scalars().first()
    if contract is None:
        contract = Contract(vendor_id=vendor.id, station_id=station.id, reference=f"{CONTRACT_REF}-{station.code}",
                            currency=CURRENCY, valid_from=START, valid_to=None, notes=NOTES, tax_name="VAT", tax_pct=Decimal("13"))
        db.add(contract)
        db.flush()
    start = max(START, contract.valid_from)
    clear: list[RateVersion] = []
    unclear: list[RateVersion] = []
    for order, (code, item, name, unit, category, rate, round_up, note) in enumerate(SERVICES, start=400):
        override, sort = _order(code, order)
        special = item.startswith(("Side letter", "NAC invoice"))
        section = item if special else f"App. 1, {item}"
        st = db.get(ServiceType, code)
        if st is None:
            st = ServiceType(code=code, name=name, unit=unit, sgha_section=section[:30], common=False, is_demo=demo)
            db.add(st)
        st.category, st.sort_order, st.adjustable = override or category, sort, code in ADJUSTABLE
        db.flush()
        source = (f"NAC {item}. {note}" if special else f"{SOURCE} item {item}. {note}").strip().rstrip(".")[:200]
        existing = db.execute(select(RateVersion).where(RateVersion.contract_id == contract.id, RateVersion.service_code == code,
                                                        RateVersion.status != "RETIRED")).scalars().all()
        if reload and existing:
            continue                      # a later version only adds what is missing; the team's edits stay
        if any(r.status == "APPROVED" for r in existing):
            continue                      # an approved rate stays; the contract team corrects it if needed
        values = dict(unit_rate=Decimal(rate or "0"), on_quotation=rate is None, round_up=round_up,
                      min_quantity=None, basis="UNIT", percent=None, percent_of="", quantity_from="",
                      effective_from=start, effective_to=None, source_note=source, created_by=entered_by.id)
        draft = next((r for r in existing if r.status == "DRAFT"), None)
        if draft is None:
            draft = RateVersion(contract_id=contract.id, service_code=code, status="DRAFT", **values)
            db.add(draft)
        else:                             # e.g. the charge-note draft for the same item: Appendix 1 rate wins
            for k, v in values.items():
                setattr(draft, k, v)
        (unclear if "UNCLEAR" in note else clear).append(draft)
    apply_order_and_names(db)
    have = {a.code for a in db.execute(select(RateAdjustment).where(RateAdjustment.contract_id == contract.id)).scalars()}
    for sort, (code, label, pct, condition, active) in enumerate(ADJUSTMENTS):
        if code not in have:
            db.add(RateAdjustment(contract_id=contract.id, code=code, label=label, percent=Decimal(pct), condition=condition,
                                  active=active, sort_order=sort, source_note="Basic handling adjustments (side letter)"))
    db.flush()
    return contract, clear, unclear
