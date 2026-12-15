"""Dhaka (DAC), Hazrat Shahjalal International Airport: Biman Bangladesh Airlines, Annex B1.1 to the IATA SGHA of
January 2018, valid 15 July 2024 to 14 July 2027 (it replaces Annex B1.0 and its addenda N.1 and N.2). Biman bills
the ground handling invoice, in USD.

How each clause is held:
- 1.2: basic handling A320 (MTOW 77 t), ground time 1 hour, USD 2,200 per turnaround. Another type or MTOW is
  charged at Biman's published rate (1.2.1), so the line is not locked to the A320: the station records it for
  the flight it handled.
- 1.3: cargo and mail, import and export, USD 0.07 per kg chargeable weight (fills from cargo in + out).
- 1.4: EDI messages FWB 10 per AWB, FHL 10 per house AWB, FFM 25 per flight.
- 2.2 cancellation notified less than 6 hours before arrival, 2.5 return to ramp with a change of load and 2.6
  technical landing: 50% of the basic charge, as percentage lines.
- Appendix A: every additional charge, narrow body (A319/A320) and wide body. Per-departing-passenger lines
  (DCS check-in in the carrier's system 0.80) fill from Total POB; boarding passes and tags are counted.
- 2.8: no extra charge at night, on weekends or holidays. Appendix note: 25% extra on manpower and equipment for
  non-scheduled, charter or seasonal flights (a percentage line). Disbursements cost + 10% (3.1).
- VAT and government taxes are excluded (1.2.2) and government charges are paid by the carrier directly (2.3).
- The bank guarantee of paragraph 8.2 is deliberately not stored.

Biman's October 2026 invoice bills HEAD SET at 136 a flight; Appendix A gives head set 46 and flight deck
communication 40 (together 86). The agreement's rates are held so the difference shows; flagged.
Loaded as DRAFT rates; a second contract-team member approves them after checking against the agreement.
"""
from datetime import date

from sqlalchemy.orm import Session

from . import _table

CONTRACT_REF = "BIMAN-H9-DAC-B1.1"
VENDOR = ("BIMAN", "Biman Bangladesh Airlines Ltd (ground handling)")
CURRENCY = "USD"
START = date(2024, 7, 15)
END = date(2027, 7, 14)
INVOICE_KIND = "GROUND_HANDLING"
STATION_HINT = "DAC"
SOURCE = "Biman Annex B1.1 DAC"
NOTES = ("Annex B1.1 (SGHA Jan 2018), Hazrat Shahjalal Intl, Dhaka, 15 Jul 2024 - 14 Jul 2027. Basic A320 1 hour ground time "
         "USD 2,200. No extra charge at night, weekends or holidays; 25% extra on manpower and equipment for non-scheduled, "
         "charter or seasonal flights. VAT and government taxes excluded. Disbursements cost + 10%. Cancellation notified "
         "less than 6 hours before arrival: 50% of basic.")

MAIN = "Ground handling invoice (Biman)"
OTHER = "Other Biman services"
EQUIP = "Biman equipment and manpower"
CARGO = "Cargo (Biman)"
TURN = "BG_TURN"


def one(amount):
    return [(amount, START, END, None, None)]


def nb(narrow: str, wide: str | None, code: str, section: str, name: str, unit: str, cat: str = OTHER, up: bool = False):
    """A narrow-body line (the fleet's A319/A320) and, where Appendix A has a wide-body rate, a wide-body line."""
    opts = {"up": True} if up else {}
    rows = [(code, section, f"{name}" + (", narrow body" if wide else ""), unit, cat, None, one(narrow), dict(opts))]
    if wide:
        rows.append((code + "_WB", section, f"{name}, wide body", unit, cat, None, one(wide), dict(opts)))
    return rows


SERVICES = [
    # The columns of Biman's invoice, in its order.
    ("BG_TURN", "1.2", "Basic handling A320 (MTOW 77 t), 1 hour ground time", "per turnaround", MAIN, None, one("2200"),
     {"note": "another aircraft type or MTOW: Biman's published rate (1.2.1)"}),
    ("BG_DCS", "App A 6.2.1", "DCS charge, check-in in the carrier's system", "per departing passenger", MAIN, None, one("0.80"),
     {"note": "the invoice's DCS CHARGE column: passengers x 0.80"}),
    ("BG_HEADSET", "App A 3.5.1", "Head set", "per flight", MAIN, None, one("46"),
     {"unclear": "Biman's Oct 2026 invoice bills 136 a flight; Appendix A gives head set 46 (+ flight deck communication 40 = 86)"}),
    ("BG_PAX_STEP", "App A 3.6.1 (1)", "Pax step, narrow body (one step free within the ground time at a remote bay)", "per hour or part",
     MAIN, None, one("90"), {"up": True}),
    ("BG_RAMP_COACH", "App A 3.6.2 (1)", "Ramp coach (passenger transport on apron), narrow body", "per flight", MAIN, None, one("150"), {}),
    ("BG_WCHR", "App A 2.1.3 (2)", "WCHR, wheelchair (without ambulift)", "per passenger", MAIN, None, one("20"), {}),
    ("BG_AIR_START", "App A 3.4.1 (5)", "Air start unit, narrow body", "per start", MAIN, None, one("100"), {}),
    ("BG_TOW_BAR", "App A 3.8.2 (b)", "Extra tow bar", "per tow", MAIN, None, one("25"), {}),
    ("BG_PUSHBACK", "App A 3.8.1 (1)", "Extra push back, narrow body (one push included in the basic charge)", "per push", MAIN, None,
     one("100"), {}),
    ("BG_BOARDING_PASS", "App A 2.2.10 (b)", "Boarding pass (B/PASS)", "per boarding pass", MAIN, None, one("0.05"),
     {"note": "per pass issued; can be more than the passengers (e.g. 184 passes for 123 passengers on 5 Oct 2026)"}),
    ("BG_BAG_TAG", "App A 2.2.6 (a)", "Baggage tag (B/TAG)", "per tag", MAIN, None, one("0.06"), {}),
    # The rest of the annex.
    ("BG_FLIGHT_DECK", "App A 3.5.2", "Flight deck communication", "per flight", OTHER, None, one("40"), {}),
    ("BG_CANCEL", "2.2", "Cancellation notified less than 6 hours before arrival (50% of basic)", "per cancelled flight", OTHER, None, [],
     {"percent": ("50", TURN)}),
    ("BG_RAMP_RETURN", "2.5", "Return to ramp with a change of load (50% of basic)", "per flight", OTHER, None, [], {"percent": ("50", TURN)}),
    ("BG_TECH_LANDING", "2.6", "Technical landing, non-commercial (50% of basic)", "per landing", OTHER, None, [], {"percent": ("50", TURN)}),
    ("CARGO_BG", "1.3.1/1.3.2", "Cargo and mail handling, import and export (chargeable weight)", "per kg", CARGO, None, one("0.07"), {}),
    ("BG_EDI_FWB", "1.4", "EDI message FWB (AWB data capture and transmission)", "per AWB", CARGO, None, one("10"), {}),
    ("BG_EDI_FHL", "1.4", "EDI message FHL (house AWB capture and transmission)", "per house AWB", CARGO, None, one("10"), {}),
    ("BG_EDI_FFM", "1.4", "EDI message FFM", "per flight", CARGO, None, one("25"), {}),
    *nb("35", "45", "BG_TRC", "App A 1.3.2", "Turnaround coordinator", "per hour or part", up=True),
    ("BG_UMNR", "App A 2.1.3 (1)", "Unaccompanied minor", "per passenger", OTHER, None, one("30"), {}),
    ("BG_VIP", "App A 2.1.3 (3)", "VIP assistance", "per passenger", OTHER, None, one("30"), {}),
    ("BG_DEPORTEE", "App A 2.1.3 (5)", "Deportee handling (without meal)", "per passenger", OTHER, None, one("25"), {}),
    ("BG_AMBULIFT", "App A 2.1.3 (6)", "Ambulift", "per service", OTHER, None, one("110"), {}),
    ("BG_PAX_ASSIST", "App A 2.1.4 (5)", "Passenger assistance (interrupted, delayed or cancelled flight)", "per man-hour", OTHER, None,
     one("30"), {"up": True}),
    ("BG_EXCESS_BAG", "App A 2.2.5 (c)", "Excess baggage fee collection (10% of the amount collected)", "per flight (type the amount)",
     OTHER, None, [(None, START, END, None, None)], {"note": "10% of the excess baggage fees collected on the flight"}),
    ("BG_MISHANDLED", "App A 2.3.4 (5)", "Mishandled baggage handling, storage or screening", "per bag per day", OTHER, None, one("10"), {}),
    ("BG_PALLET_BUILD", "App A 3.1.3", "Pallet build-up for baggage", "per pallet", OTHER, None, one("40"), {}),
    *nb("105", "210", "BG_GPU", "App A 3.4.1 (1)", "Ground power unit", "per hour or part", EQUIP, up=True),
    *nb("150", "235", "BG_ACU", "App A 3.4.1 (3)", "Air condition unit", "per hour or part", EQUIP, up=True),
    ("BG_AIR_START_WB", "App A 3.4.1 (5)", "Air start unit, wide body", "per start", EQUIP, None, one("180"), {}),
    ("BG_PAX_STEP_WB", "App A 3.6.1 (1)", "Passenger step, wide body", "per hour or part", EQUIP, None, one("120"), {"up": True}),
    ("BG_RAMP_COACH_WB", "App A 3.6.2 (1)", "Passenger transport on apron, wide body", "per flight", EQUIP, None, one("200"), {}),
    *nb("50", "75", "BG_CREW_TRANSPORT", "App A 3.6.2 (2)", "Crew transport on apron", "per flight", EQUIP),
    *nb("50", "75", "BG_FIRST_TRANSPORT", "App A 3.6.2", "First class passenger transport on apron", "per flight", EQUIP),
    ("BG_VIP_TRANSPORT", "App A 3.6.2", "VIP transport on apron", "per trip", EQUIP, None, one("25"), {}),
    ("BG_MDL", "App A 3.6.3", "Main deck cargo loader", "per hour or part", EQUIP, None, one("325"), {"up": True}),
    *nb("250", "300", "BG_LDL", "App A 3.6.3", "Lower deck loader", "per hour or part", EQUIP, up=True),
    ("BG_TRANSPORTER", "App A 3.6.3", "Transporter", "per hour or part", EQUIP, None, one("150"), {"up": True}),
    ("BG_BELT", "App A 3.6.3", "Conveyor belt loader (two belts included)", "per hour or part", EQUIP, None, one("110"), {"up": True}),
    ("BG_TRACTOR", "App A 3.6.3", "Towing tractor", "per hour or part", EQUIP, None, one("75"), {"up": True}),
    ("BG_FORKLIFT_3", "App A 3.6.3", "Fork lift up to 3 tonnes", "per hour or part", EQUIP, None, one("80"), {"up": True}),
    ("BG_FORKLIFT_3PLUS", "App A 3.6.3", "Fork lift above 3 tonnes", "per hour or part", EQUIP, None, one("90"), {"up": True}),
    ("BG_CRANE", "App A 3.6.3", "Mobile crane", "per hour or part", EQUIP, None, one("220"), {"up": True}),
    ("BG_DELIVERY_ARR", "App A 3.6.4", "Delivery at arrival (baggage or mobility devices at the aircraft door)", "per flight", OTHER, None,
     one("25"), {}),
    ("BG_LOAD_GUARD", "App A 3.6.9 (a)", "Security guard for special loads", "per man-hour", OTHER, None, one("25"), {"up": True}),
    ("BG_PUSHBACK_WB", "App A 3.8.1 (1)", "Push back, wide body", "per push", EQUIP, None, one("200"), {}),
    *nb("100", "200", "BG_TOWING", "App A 3.8.1 (2)", "Towing", "per tow", EQUIP),
    ("BG_WING_WALKER", "App A 3.8.1 (4)", "Wing-walker", "per man-hour or part", OTHER, None, one("45"), {"up": True}),
    ("BG_BYPASS_PIN", "App A 3.8.3", "By-pass pin", "per service", OTHER, None, one("5"), {}),
    *nb("108", "264", "BG_CLEANING", "App A 3.10.1 (b)", "Cleaning of aircraft", "per service"),
    ("BG_DISINFECTION", "App A 3.10.4", "Disinfection of aircraft (as per Biman engineering circular)", "per service (type the amount)",
     OTHER, None, [(None, START, END, None, None)], {}),
    *nb("85", "90", "BG_TOILET", "App A 3.11.1", "Toilet service", "per service"),
    *nb("70", "90", "BG_WATER", "App A 3.12.1 (a)", "Water service", "per service"),
    ("BG_VHF", "App A 4.2.3", "Company channel VHF 131.600 MHz", "per flight", OTHER, None, one("20"), {}),
    *nb("150", "250", "BG_FLIGHT_OPS", "App A 4.3", "Flight operation charge", "per service"),
    ("BG_DCS_HANDLER", "App A 6.2.1", "DCS in the handler's system", "per passenger", OTHER, None, one("1.00"), {}),
    ("BG_ULD_STORAGE", "App A 6.3.5", "ULD storage", "per day", OTHER, None, one("5"), {}),
    *nb("150", "250", "BG_DOC_CHECK", "App A 7.1.4 (a)(1)", "Verification of passengers (travel document checking)", "per flight"),
    *nb("60", "120", "BG_BAG_ID", "App A 7.1.4 (3)", "Security baggage identification under the aircraft / offload", "per flight"),
    ("BG_OFFLOAD_BAG", "App A 7.1.4 (4)", "Offloading baggage before load on the aircraft", "per bag", OTHER, None, one("10"), {}),
    ("BG_SAFEGUARD", "App A 7.4.3", "Safeguard all load", "per man-hour", OTHER, None, one("25"), {"up": True}),
    *nb("200", "300", "BG_SECURITY", "App A 7.5.1 (a)", "Security service", "per flight"),
    ("BG_ENGINEER", "App A 8.3", "Aircraft maintenance engineer", "per man-hour", EQUIP, None, one("60"), {"up": True}),
    ("BG_SKILLED_MECH", "App A 8.3", "Skilled mechanic", "per man-hour", EQUIP, None, one("45"), {"up": True}),
    ("BG_SEMI_MECH", "App A 8.3", "Semi-skilled mechanic", "per man-hour", EQUIP, None, one("40"), {"up": True}),
    ("BG_LABOUR", "App A", "Unskilled labour", "per man-hour", EQUIP, None, one("30"), {"up": True}),
    ("BG_GH_STAFF", "App A", "Ground handling staff", "per man-hour", EQUIP, None, one("30"), {"up": True}),
    ("BG_SEC_SUPERVISOR", "App A", "Security supervisor", "per man-hour", EQUIP, None, one("30"), {"up": True}),
    ("BG_SEC_GUARD", "App A", "Security guard", "per man-hour", EQUIP, None, one("25"), {"up": True}),
    ("BG_DOLLY", "App A", "Pallet or container dolly", "per hour", EQUIP, None, one("20"), {"up": True}),
]

# The columns of Biman's invoice, in its order: already on every new Dhaka flight at quantity 0.
PRESELECTED = ["BG_TURN", "BG_DCS", "BG_HEADSET", "BG_PAX_STEP", "BG_RAMP_COACH", "BG_WCHR", "BG_AIR_START", "BG_TOW_BAR",
               "BG_PUSHBACK", "BG_BOARDING_PASS", "BG_BAG_TAG"]


def apply_order(db: Session) -> None:
    _table.apply_order(db, SERVICES, PRESELECTED, 1000, 1020)


def upgrade(db: Session, contract, entered_by) -> list[str]:
    return _table.add_missing(db, __import__(__name__, fromlist=["x"]), contract, entered_by)


def summary() -> dict:
    return {"title": "Dhaka, Biman Bangladesh ground handling", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": END.isoformat(), "services": len(SERVICES),
            "rates": _table.count_rates(SERVICES), "unclear": sum(1 for s in SERVICES if s[7].get("unclear"))}


def load(db, station, entered_by, demo: bool = False):
    return _table.load(db, __import__(__name__, fromlist=["x"]), station, entered_by, demo)
