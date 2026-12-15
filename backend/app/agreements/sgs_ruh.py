"""Riyadh (RUH): Saudi Ground Services Company (SGS), Annex B.3.1 to the IATA SGHA of January 2018, King Khaled
International Airport, valid 1 January 2023 to 31 December 2025. SGS bills the ground handling invoice. All in SAR.

The annex is the same as Dammam's (B.2.1) except the airport fee, here the RAC fee (100 per arrival and per departure
served, through SAAS). How each clause is held:
- 1.1.2: basic handling A319/A320, 90 minutes ground time: 6,050 in 2023, then 3% a year (note 2): 6,231.50 in 2024,
  6,418.45 in 2025. No later rate has been given for Riyadh, so 6,418.45 goes on being used after 2025 (shown as the
  last rate) until a new agreement or rate is entered.
- 1.7: 10% extra when the whole handling is between 22:00 and 06:00: a night line, 6,655.00 / 6,854.65 / 7,060.30.
- 1.2 technical landing, 1.4 return to ramp with a change of load, 2.2 cancellation after check-in: 50% of basic;
  2.3 delay beyond the maximum ground time: 20% (1 to 3 hours) or 40% (3 to 24 hours) of basic. Percentage lines.
- Note 3: GACA fee SAR 1 per arriving and per departing international passenger. 2.5: excess baggage ticket SAR 20
  + VAT 15% = 23. 2.6 to 2.12: additional services, equipment beyond the ground time, left-behind baggage storage,
  buses (SAAS), DCS stationery, extra check-in staff.
- VAT 15% on domestic invoices is not set (international flights). The deposit and bank account (paragraph 7) are
  deliberately not stored.
The lines already on a new flight are those of SGS's Riyadh invoice for April 2025, in its order. On that invoice:
- "Delay 40%" is 2,492.60 = 40% of 6,231.50 (the 2024 rate) while the basic handling is billed at the 2025 rate
  6,418.45; the system works out 40% of the flight's basic rate (2,567.38 in 2025).
- A line "Basic ground handeling services (Day services)" at 1,600 is the towing rate (2.6, 3.8.1 (2)).
- EBT and ticket sales commission: 19 tickets x (20 + 15% VAT) = 437.
Loaded as DRAFT rates; a second contract-team member approves them after checking against the annex.
"""
from datetime import date

from sqlalchemy.orm import Session

from . import _table

CONTRACT_REF = "SGS-H9-RUH-B3.1"
VENDOR = ("SGS-RUH", "Saudi Ground Services Company (SGS), Riyadh")
CURRENCY = "SAR"
START = date(2023, 1, 1)
END = date(2025, 12, 31)
INVOICE_KIND = "GROUND_HANDLING"
STATION_HINT = "RUH"
SOURCE = "SGS Annex B.3.1 RUH"
NOTES = ("Annex B.3.1 (SGHA Jan 2018), King Khaled Intl, Riyadh, valid 1 Jan 2023 - 31 Dec 2025; basic rate +3% a year after "
         "the first year; the 2025 rate goes on being used until a new rate is entered. Night (22:00-06:00, whole handling) +10%. "
         "No extra charge on holidays or weekends. Disbursements cost + 10%. VAT 15% on domestic only.")

MAIN = "Ground handling invoice (SGS RUH)"
EXTRA = "Ground handling charges (SGS RUH)"
EBT = "Excess baggage ticket (SGS RUH)"
EQUIP = "Equipment beyond ground time (SGS RUH)"
OTHER = "Other SGS RUH services"
NB = "A319,A320"
TURNS = "SGR_TURN,SGR_TURN_NIGHT"

Y23, Y24, Y25 = (date(2023, 1, 1), date(2023, 12, 31)), (date(2024, 1, 1), date(2024, 12, 31)), (date(2025, 1, 1), date(2025, 12, 31))


def one(amount):
    return [(amount, None, None, None, None)]


def yearly(a23: str, a24: str, a25: str):
    """2023, 2024 and 2025; after 2025 the 2025 rate goes on being used until a new rate is entered."""
    return [(a23, *Y23, None, None), (a24, *Y24, None, None), (a25, *Y25, None, None)]


SERVICES = [
    # The lines of SGS's invoice (as at Dammam), in its order.
    ("SGR_TURN_NIGHT", "para 1.1.2, 1.7", "Basic ground handling services (night services), A319/A320", "per turnaround", MAIN, NB,
     yearly("6655.00", "6854.65", "7060.30"), {"note": "basic rate + 10% when the whole handling is between 22:00 and 06:00"}),
    ("SGR_TURN", "para 1.1.2", "Basic ground handling services (day services), A319/A320", "per turnaround", MAIN, NB,
     yearly("6050.00", "6231.50", "6418.45"), {"note": "6,050 in 2023, then 3% more each year"}),
    ("SGR_PUSHBACK", "2.6 (3.8.1 (1))", "Push back (including tow bar, if available)", "per push", EXTRA, None, one("500"), {}),
    ("SGR_TOILET", "2.6 (3.11)", "Lavatory services", "per service", EXTRA, None, one("290"), {}),
    ("SGR_WATER", "2.6 (3.12)", "Water service", "per service", EXTRA, None, one("290"), {}),
    ("SGR_WHEELCHAIR", "2.6 (2.1.3 (2))", "Wheelchair handling", "per passenger", EXTRA, None, one("70"), {}),
    ("SGR_GACA_ARR", "1.1.2 note 3", "GACA charges at international airport, arriving passenger", "per arriving passenger", EXTRA, None, one("1"), {}),
    ("SGR_GACA_DEP", "1.1.2 note 3", "GACA charges at international airport, departing passenger", "per departing passenger", EXTRA, None, one("1"), {}),
    ("SGR_CREW_HANDLING", "2.6 (4.4.4)", "Crew handling services", "per flight", EXTRA, None, one("400"), {}),
    ("SGR_ACU", "2.6 (3.4.1 (3))", "ACU, air-conditioning unit", "per hour or part", EXTRA, None, one("500"), {"up": True}),
    ("SGR_ASU", "2.6 (3.4.1 (5))", "ASU, air start unit", "per start", EXTRA, None, one("500"), {}),
    ("SGR_CREW_BUS", "2.9", "Crew bus (arrival or departure)", "per bus per one-way trip", EXTRA, None, one("200"), {}),
    ("SGR_GPU", "2.6 (3.4.1 (1))", "GPU, ground power unit", "per hour or part", EXTRA, None, one("500"), {"up": True}),
    ("SGR_HEADSET", "2.6 (3.5.1/2)", "Headset (communication with flight deck), first use free", "per flight", EXTRA, None, one("500"), {}),
    ("SGR_PAX_BUS", "2.9", "Pax bus, narrow body (arrival or departure, up to 3 trips)", "per arrival or departure flight", EXTRA, None,
     one("550"), {}),
    ("SGR_DEPORTEE_BUS", "2.9", "Deportee pax bus", "per bus per one-way trip", EXTRA, None, one("400"), {}),
    ("SGR_PRINTING", "2.6", "Printing of flight documents (more than 20 pages)", "per flight", EXTRA, None, one("200"), {}),
    ("SGR_TOWING", "2.6 (3.8.1 (2))", "Towing (push back charged additionally)", "per one-way trip", EXTRA, None, one("1600"),
     {"note": "on the Apr 2025 invoice as 'Basic ground handeling services (Day services)' at 1,600"}),
    ("SGR_OFFLOAD_NOSHOW", "2.6 (7.1.4 (4))", "Offload no-show pax baggage", "per passenger", EXTRA, None, one("160"), {}),
    ("SGR_LB_CART", "2.11", "Baggage cart for left behind baggage", "per day or part", EXTRA, None, one("500"), {"up": True}),
    ("SGR_CARGO_APRON", "2.6 (3.6.5 (a) 2)", "General cargo apron transportation", "per flight per one-way trip", EXTRA, None, one("150"), {}),
    ("SGR_WINDSHIELD", "2.6 (3.9.1 (a))", "Windshield cleaning", "per service", EXTRA, None, one("485"), {}),
    ("SGR_MEDICAL_LIFT", "2.6 (2.1.3 (6))", "Medical lift handling (arrival or departure)", "per one-way trip", EXTRA, None, one("300"), {}),
    ("SGR_EBT", "para 2.5", "EBT and ticket sales commission (SAR 20 + VAT 15%)", "per ticket", EBT, None, one("23"),
     {"note": "SAR 20 each plus VAT 15%, collected from the passenger, as billed on the invoice"}),
    # The rest of the annex.
    ("SGR_DELAY_20", "para 2.3", "Delay beyond the maximum ground time, 1 to 3 hours (20% of basic)", "per flight", EXTRA, None, [],
     {"percent": ("20", TURNS)}),
    ("SGR_DELAY_40", "para 2.3", "Delay beyond the maximum ground time, 3 to 24 hours (40% of basic)", "per flight", EXTRA, None, [],
     {"percent": ("40", TURNS)}),
    ("SGR_TECH_LANDING", "para 1.2", "Technical landing without change of load (50% of the basic rate)", "per landing", MAIN, None, [],
     {"percent": ("50", TURNS)}),
    ("SGR_RAMP_RETURN", "para 1.4", "Return to ramp with a change of load (50% of the basic rate)", "per flight", MAIN, None, [],
     {"percent": ("50", TURNS)}),
    ("SGR_CANCEL", "para 2.2", "Flight cancelled after check-in opened (50% of the basic rate)", "per cancelled flight", MAIN, None, [],
     {"percent": ("50", TURNS)}),
    ("SGR_RAC_FEE_ARR", "2.12", "RAC fee, arrival", "per arrival served flight", OTHER, None, one("100"), {}),
    ("SGR_RAC_FEE_DEP", "2.12", "RAC fee, departure", "per departure served flight", OTHER, None, one("100"), {}),
    ("SGR_PAX_BUS_WB", "2.9", "Passenger bus, wide body (arrival or departure, up to 6 trips)", "per arrival or departure flight", OTHER, None,
     one("750"), {}),
    ("SGR_PAX_BUS_ADDL", "2.9", "Additional pax bus", "per bus per one-way trip", OTHER, None, one("200"), {}),
    ("SGR_VIP_TRANSPORT", "2.9", "VIP passenger transport", "per bus per one-way trip", OTHER, None, one("450"), {}),
    ("SGR_DEPORTEE", "para 2.8", "Deportee baggage handling (deportees)", "per deportee", EXTRA, None, one("15"), {}),
    ("SGR_TRANSIT_PAX", "2.6", "Transit passenger handling", "per flight", EXTRA, None, one("430"), {}),
    ("SGR_SCM_UCM", "2.6 (6.3.3)", "Dispatch of SCM/UCM messages", "per telex", OTHER, None, one("115"), {}),
    ("SGR_BAGGAGE_ID", "2.6 (7.1.4 (3))", "Baggage identification", "per flight", OTHER, None, one("715"), {}),
    ("SGR_DCS_STATIONERY", "para 2.10", "DCS stationery (1 boarding pass + 2 baggage tags)", "per set", OTHER, None, one("3"), {}),
    ("SGR_DCS_EXTRA", "para 2.9", "Stationery: extra boarding pass", "per boarding pass", EXTRA, None, one("1"), {}),
    ("SGR_DCS_EXTRA_TAG", "para 2.9", "Stationery: extra baggage tag", "per baggage tag", EXTRA, None, one("1"), {}),
    ("SGR_EXTRA_COUNTER", "para 2.12", "Check-in staff for an additional counter", "per staff per flight", OTHER, None, one("350"), {}),
    ("SGR_EQ_MDL", "para 2.7", "Main deck loader, beyond ground time", "per hour or part", EQUIP, None, one("1450"), {"up": True}),
    ("SGR_EQ_LDL", "para 2.7", "Lower deck loader, beyond ground time", "per hour or part", EQUIP, None, one("985"), {"up": True}),
    ("SGR_EQ_BELT", "para 2.7", "Conveyor belt, beyond ground time", "per hour or part", EQUIP, None, one("460"), {"up": True}),
    ("SGR_EQ_TRACTOR", "para 2.7", "Baggage tractor, beyond ground time", "per hour or part", EQUIP, None, one("460"), {"up": True}),
    ("SGR_EQ_TRANSPORTER", "para 2.7", "Transporter, beyond ground time", "per hour or part", EQUIP, None, one("870"), {"up": True}),
    ("SGR_EQ_STEP", "para 2.7", "Passenger step (beyond ground time)", "per hour or part", EXTRA, None, one("690"), {"up": True}),
    ("SGR_EQ_CART", "para 2.7", "Baggage cart or trolley, beyond ground time", "per hour or part", EQUIP, None, one("137"), {"up": True}),
    ("SGR_EQ_PALLET_DOLLY", "para 2.7", "Pallet dolly, beyond ground time", "per hour or part", EQUIP, None, one("137"), {"up": True}),
    ("SGR_EQ_CONT_DOLLY", "para 2.7", "Container dolly, beyond ground time", "per hour or part", EQUIP, None, one("71"), {"up": True}),
    ("SGR_LB_PALLET_DOLLY", "para 2.11", "Pallet dolly for left behind baggage", "per day or part", OTHER, None, one("1000"), {"up": True}),
    ("SGR_LB_CONT_DOLLY", "para 2.11", "Container dolly for left behind baggage", "per day or part", OTHER, None, one("1000"), {"up": True}),
]

# The lines of SGS's Riyadh invoice (April 2025), in its order: already on every new Riyadh flight at quantity 0.
PRESELECTED = ["SGR_TURN", "SGR_TURN_NIGHT", "SGR_PUSHBACK", "SGR_TOILET", "SGR_WATER", "SGR_GACA_ARR", "SGR_GACA_DEP",
               "SGR_WHEELCHAIR", "SGR_DEPORTEE", "SGR_TRANSIT_PAX", "SGR_OFFLOAD_NOSHOW", "SGR_DCS_EXTRA", "SGR_DCS_EXTRA_TAG",
               "SGR_DELAY_40", "SGR_HEADSET", "SGR_ASU", "SGR_TOWING", "SGR_EQ_STEP", "SGR_EBT"]


def apply_order(db: Session) -> None:
    _table.apply_order(db, SERVICES, PRESELECTED, 1300, 1330)


def upgrade(db: Session, contract, entered_by) -> list[str]:
    mod = __import__(__name__, fromlist=["x"])
    return _table.refresh_rates(db, mod, contract, entered_by) + _table.add_missing(db, mod, contract, entered_by)


def summary() -> dict:
    return {"title": "Riyadh, Saudi Ground Services", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": END.isoformat(), "services": len(SERVICES),
            "rates": _table.count_rates(SERVICES), "unclear": sum(1 for s in SERVICES if s[7].get("unclear"))}


def load(db, station, entered_by, demo: bool = False):
    return _table.load(db, __import__(__name__, fromlist=["x"]), station, entered_by, demo)
