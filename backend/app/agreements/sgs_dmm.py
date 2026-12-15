"""Dammam (DMM): Saudi Ground Services Company (SGS), Annex B.2.1 to the IATA SGHA of January 2018, King Fahad
International Airport, valid 1 January 2023 to 31 December 2025. SGS bills the ground handling invoice. All in SAR.

Sources:
- Annex B.2.1 (signed 21 Dec 2022).
- The station's SGS invoice summary for January 2026 ("new agreement from Jan 2026"; that agreement was not
  provided): which lines are billed and at what rate.

How each clause is held:
- Paragraph 1.1.2: basic handling A319/A320, 90 minutes ground time, 6,050 in the first year and 3% more each year
  after (note 2): 6,050 in 2023, 6,231.50 in 2024, 6,418.45 in 2025.
- Paragraph 1.7: 10% extra when the whole handling is between 22:00 and 06:00: a night line, 6,655.00 /
  6,854.65 / 7,060.30.
- From January 2026 the invoice bills the day handling at 5,777.00 and the night handling at 6,065.85 (5% above
  the day rate), and shows a third rate of 3,209.22 = 50% of 6,418.45 (likely the 50% handling of paragraphs 1.2, 1.4
  and 2.2). Held from 1 Jan 2026, flagged.
- Paragraph 2.3: delay beyond the maximum ground time, 20% (1 to 3 hours) or 40% (3 to 24 hours) of the basic rate.
  The invoice's 40% line is 2,567.38 = 40% of 6,418.45, the 2025 basic rate: held as those amounts, flagged.
- Paragraphs 1.2, 1.4 and 2.2: technical landing, return to ramp with a change of load, and cancellation after
  check-in opened: 50% of the basic rate, as percentage lines.
- Note 3: GACA fee SAR 1 per arriving and per departing international passenger.
- Paragraph 2.5: excess baggage ticket SAR 20 plus VAT 15% = 23 each, as on the invoice (collected from passengers).
- Paragraph 2.6 to 2.12: additional services, equipment beyond the ground time, storage of left-behind baggage,
  passenger and crew buses (through SAAS), DACO fee 100 per arrival and per departure served, DCS stationery.
- Disbursements cost + 10% (para 3.1); VAT 15% on domestic invoices (para 2.9) is not set: these are international
  flights. The deposit and bank account in paragraph 7 are deliberately not stored.
Loaded as DRAFT rates; a second contract-team member approves them after checking against the sources.
"""
from datetime import date

from sqlalchemy.orm import Session

from . import _table

CONTRACT_REF = "SGS-H9-DMM-B2.1"
VENDOR = ("SGS", "Saudi Ground Services Company (SGS)")
CURRENCY = "SAR"
START = date(2023, 1, 1)
INVOICE_KIND = "GROUND_HANDLING"
STATION_HINT = "DMM"
SOURCE = "SGS Annex B.2.1 DMM"
NOTES = ("Annex B.2.1 (SGHA Jan 2018), KFIA Dammam, valid 1 Jan 2023 - 31 Dec 2025; basic rate +3% a year after the first year. "
         "From Jan 2026 rates as billed on SGS's invoice (new agreement from Jan 2026, not provided). Night (22:00-06:00, whole "
         "handling) +10% under B.2.1. No extra charge on holidays or weekends. Disbursements cost + 10%. VAT 15% on domestic only.")

MAIN = "Ground handling invoice (SGS)"
EXTRA = "Ground handling charges (SGS)"
EBT = "Excess baggage ticket (SGS)"
EQUIP = "Equipment beyond ground time (SGS)"
OTHER = "Other SGS services"
NB = "A319,A320"
TURNS = "SGS_TURN,SGS_TURN_NIGHT"

Y23, Y24, Y25 = (date(2023, 1, 1), date(2023, 12, 31)), (date(2024, 1, 1), date(2024, 12, 31)), (date(2025, 1, 1), date(2025, 12, 31))
NEW = date(2026, 1, 1)
NEW_RATE = "rate as on SGS's January 2026 invoice (new agreement from Jan 2026, not provided)"


def one(amount):
    return [(amount, None, None, None, None)]


def yearly(a23: str, a24: str, a25: str, new: str | None = None):
    rows = [(a23, *Y23, None, None), (a24, *Y24, None, None), (a25, *Y25, None, None)]
    return rows + ([(new, NEW, None, None, None)] if new else [])


SERVICES = [
    # The lines of SGS's January 2026 invoices, in their order.
    ("SGS_TURN_NIGHT", "para 1.1.2, 1.7", "Basic ground handling services (night services), A319/A320", "per turnaround", MAIN, NB,
     yearly("6655.00", "6854.65", "7060.30", "6065.85"), {"unclear": NEW_RATE + " for 2026 onwards; up to 2025 the basic rate + 10%"}),
    ("SGS_TURN", "para 1.1.2", "Basic ground handling services (day services), A319/A320", "per turnaround", MAIN, NB,
     yearly("6050.00", "6231.50", "6418.45", "5777.00"), {"unclear": NEW_RATE + " for 2026 onwards; up to 2025 6,050 + 3% a year"}),
    ("SGS_TURN_3209", "invoice", "Basic ground handling services (day services), 3,209.22: 50% handling", "per flight (as invoiced)", MAIN, NB,
     [("3209.22", NEW, None, None, None)], {"unclear": "third rate on the Jan 2026 invoice, no quantity; = 50% of 6,418.45 (2025 basic), likely the 50% rate for a technical landing, return to ramp or cancellation"}),
    ("SGS_PUSHBACK", "2.6 (3.8.1 (1))", "Push back (including tow bar, if available)", "per push", EXTRA, None, one("500"), {}),
    ("SGS_TOILET", "2.6 (3.11)", "Lavatory services", "per service", EXTRA, None, one("290"), {}),
    ("SGS_WATER", "2.6 (3.12)", "Water service", "per service", EXTRA, None, one("290"), {}),
    ("SGS_WHEELCHAIR", "2.6 (2.1.3 (2))", "Wheelchair handling", "per passenger", EXTRA, None, one("70"), {}),
    ("SGS_GACA_ARR", "1.1.2 note 3", "GACA charges at international airport, arriving passenger", "per arriving passenger", EXTRA, None, one("1"), {}),
    ("SGS_GACA_DEP", "1.1.2 note 3", "GACA charges at international airport, departing passenger", "per departing passenger", EXTRA, None, one("1"), {}),
    ("SGS_PAX_STEP", "invoice", "Pax step", "per use (as invoiced)", EXTRA, None, one("500"),
     {"unclear": "500 on the invoice; paragraph 2.7 gives passenger step (normal) 690 per hour beyond the ground time"}),
    ("SGS_CREW_HANDLING", "2.6 (4.4.4)", "Crew handling services", "per flight", EXTRA, None, one("400"), {}),
    ("SGS_ACU", "2.6 (3.4.1 (3))", "ACU, air-conditioning unit", "per hour or part", EXTRA, None, one("500"), {"up": True}),
    ("SGS_ASU", "2.6 (3.4.1 (5))", "ASU, air start unit", "per start", EXTRA, None, one("500"), {}),
    ("SGS_CREW_BUS", "2.9", "Crew bus (arrival or departure)", "per bus per one-way trip", EXTRA, None, one("200"), {}),
    ("SGS_GPU", "2.6 (3.4.1 (1))", "GPU, ground power unit", "per hour or part", EXTRA, None, one("500"), {"up": True}),
    ("SGS_HEADSET", "2.6 (3.5.1/2)", "Headset (communication with flight deck), first use free", "per flight", EXTRA, None, one("500"), {}),
    ("SGS_PAX_BUS", "2.9", "Pax bus, narrow body (arrival or departure, up to 3 trips)", "per arrival or departure flight", EXTRA, None,
     one("550"), {}),
    ("SGS_DEPORTEE_BUS", "2.9", "Deportee pax bus", "per bus per one-way trip", EXTRA, None, one("400"), {}),
    ("SGS_DELAY_40", "para 2.3", "Departure delay charges 40% (3 to 24 hours beyond the maximum ground time)", "per flight", EXTRA, None,
     one("2567.38"), {"unclear": "2,567.38 as on the invoice = 40% of 6,418.45 (the 2025 basic rate); 40% of the 2026 day rate would be 2,310.80"}),
    ("SGS_PRINTING", "2.6", "Printing of flight documents (more than 20 pages)", "per flight", EXTRA, None, one("200"), {}),
    ("SGS_TOWING", "2.6 (3.8.1 (2))", "Towing (push back charged additionally)", "per one-way trip", EXTRA, None, one("1600"), {}),
    ("SGS_OFFLOAD_NOSHOW", "2.6 (7.1.4 (4))", "Offload no-show pax baggage", "per passenger", EXTRA, None, one("160"), {}),
    ("SGS_LB_CART", "2.11", "Baggage cart for left behind baggage", "per day or part", EXTRA, None, one("500"), {"up": True}),
    ("SGS_CARGO_APRON", "2.6 (3.6.5 (a) 2)", "General cargo apron transportation", "per flight per one-way trip", EXTRA, None, one("150"), {}),
    ("SGS_WINDSHIELD", "2.6 (3.9.1 (a))", "Windshield cleaning", "per service", EXTRA, None, one("485"), {}),
    ("SGS_MEDICAL_LIFT", "2.6 (2.1.3 (6))", "Medical lift handling (arrival or departure)", "per one-way trip", EXTRA, None, one("300"), {}),
    ("SGS_EBT", "para 2.5", "Excess baggage ticket (SAR 20 + VAT 15%)", "per ticket", EBT, None, one("23"),
     {"note": "SAR 20 each plus VAT 15%, collected from the passenger, as billed on the invoice"}),
    # The rest of the annex.
    ("SGS_DELAY_20", "para 2.3", "Departure delay charges 20% (1 to 3 hours beyond the maximum ground time)", "per flight", EXTRA, None,
     one("1283.69"), {"unclear": "20% of 6,418.45, on the same base as the invoice's 40% line"}),
    ("SGS_TECH_LANDING", "para 1.2", "Technical landing without change of load (50% of the basic rate)", "per landing", MAIN, None, [],
     {"percent": ("50", TURNS)}),
    ("SGS_RAMP_RETURN", "para 1.4", "Return to ramp with a change of load (50% of the basic rate)", "per flight", MAIN, None, [],
     {"percent": ("50", TURNS)}),
    ("SGS_CANCEL", "para 2.2", "Flight cancelled after check-in opened (50% of the basic rate)", "per cancelled flight", MAIN, None, [],
     {"percent": ("50", TURNS)}),
    ("SGS_DACO_FEE_ARR", "2.9", "DACO fee, arrival", "per arrival served flight", OTHER, None, one("100"), {}),
    ("SGS_DACO_FEE_DEP", "2.9", "DACO fee, departure", "per departure served flight", OTHER, None, one("100"), {}),
    ("SGS_PAX_BUS_WB", "2.9", "Passenger bus, wide body (arrival or departure, up to 6 trips)", "per arrival or departure flight", OTHER, None,
     one("750"), {}),
    ("SGS_PAX_BUS_ADDL", "2.9", "Additional pax bus", "per bus per one-way trip", OTHER, None, one("200"), {}),
    ("SGS_VIP_TRANSPORT", "2.9", "VIP passenger transport", "per bus per one-way trip", OTHER, None, one("450"), {}),
    ("SGS_DEPORTEE", "para 2.8", "Handling of deportees", "per passenger", OTHER, None, one("15"), {}),
    ("SGS_TRANSIT_PAX", "2.6", "Handling transit passengers", "per flight", OTHER, None, one("430"), {}),
    ("SGS_SCM_UCM", "2.6 (6.3.3)", "Dispatch of SCM/UCM messages", "per telex", OTHER, None, one("115"), {}),
    ("SGS_BAGGAGE_ID", "2.6 (7.1.4 (3))", "Baggage identification", "per flight", OTHER, None, one("715"), {}),
    ("SGS_DCS_STATIONERY", "para 2.10", "DCS stationery (1 boarding pass + 2 baggage tags)", "per set", OTHER, None, one("3"), {}),
    ("SGS_DCS_EXTRA", "para 2.10", "Additional boarding pass or baggage tag", "each", OTHER, None, one("1"), {}),
    ("SGS_EXTRA_COUNTER", "para 2.12", "Check-in staff for an additional counter", "per staff per flight", OTHER, None, one("350"), {}),
    ("SGS_EQ_MDL", "para 2.7", "Main deck loader, beyond ground time", "per hour or part", EQUIP, None, one("1450"), {"up": True}),
    ("SGS_EQ_LDL", "para 2.7", "Lower deck loader, beyond ground time", "per hour or part", EQUIP, None, one("985"), {"up": True}),
    ("SGS_EQ_BELT", "para 2.7", "Conveyor belt, beyond ground time", "per hour or part", EQUIP, None, one("460"), {"up": True}),
    ("SGS_EQ_TRACTOR", "para 2.7", "Baggage tractor, beyond ground time", "per hour or part", EQUIP, None, one("460"), {"up": True}),
    ("SGS_EQ_TRANSPORTER", "para 2.7", "Transporter, beyond ground time", "per hour or part", EQUIP, None, one("870"), {"up": True}),
    ("SGS_EQ_STEP", "para 2.7", "Passenger step (normal), beyond ground time", "per hour or part", EQUIP, None, one("690"), {"up": True}),
    ("SGS_EQ_CART", "para 2.7", "Baggage cart or trolley, beyond ground time", "per hour or part", EQUIP, None, one("137"), {"up": True}),
    ("SGS_EQ_PALLET_DOLLY", "para 2.7", "Pallet dolly, beyond ground time", "per hour or part", EQUIP, None, one("137"), {"up": True}),
    ("SGS_EQ_CONT_DOLLY", "para 2.7", "Container dolly, beyond ground time", "per hour or part", EQUIP, None, one("71"), {"up": True}),
    ("SGS_LB_PALLET_DOLLY", "para 2.11", "Pallet dolly for left behind baggage", "per day or part", OTHER, None, one("1000"), {"up": True}),
    ("SGS_LB_CONT_DOLLY", "para 2.11", "Container dolly for left behind baggage", "per day or part", OTHER, None, one("1000"), {"up": True}),
]

# The lines of SGS's invoices, in their order: already on every new Dammam flight at quantity 0.
PRESELECTED = ["SGS_TURN_NIGHT", "SGS_TURN", "SGS_TURN_3209", "SGS_PUSHBACK", "SGS_TOILET", "SGS_WATER", "SGS_WHEELCHAIR", "SGS_GACA_ARR",
               "SGS_GACA_DEP", "SGS_PAX_STEP", "SGS_CREW_HANDLING", "SGS_ACU", "SGS_ASU", "SGS_CREW_BUS", "SGS_GPU", "SGS_HEADSET",
               "SGS_PAX_BUS", "SGS_DEPORTEE_BUS", "SGS_DELAY_40", "SGS_PRINTING", "SGS_TOWING", "SGS_OFFLOAD_NOSHOW", "SGS_LB_CART",
               "SGS_CARGO_APRON", "SGS_WINDSHIELD", "SGS_MEDICAL_LIFT", "SGS_EBT"]


def apply_order(db: Session) -> None:
    _table.apply_order(db, SERVICES, PRESELECTED, 900, 930)


def upgrade(db: Session, contract, entered_by) -> list[str]:
    return _table.add_missing(db, __import__(__name__, fromlist=["x"]), contract, entered_by)


def summary() -> dict:
    return {"title": "Dammam, Saudi Ground Services", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": None, "services": len(SERVICES),
            "rates": _table.count_rates(SERVICES), "unclear": sum(1 for s in SERVICES if s[7].get("unclear"))}


def load(db, station, entered_by, demo: bool = False):
    return _table.load(db, __import__(__name__, fromlist=["x"]), station, entered_by, demo)
