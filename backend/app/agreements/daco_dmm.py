"""Dammam (DMM), King Fahad International Airport: the airport invoice of Dammam Airports Company (DACO).

Sources:
- DACO "Regulatory charges for KFIA airport, proposed regulated charges (single till, multi year)", pages 29 and 30:
  the Current column and 2025 to 2029.
- The station's DACO invoice summary for September 2026 ("new agreement from Jun 2026"): which lines are billed and
  at what rate.

What the invoice bills, against the schedule:
- Landing 15 per tonne: A320 (77 t) 1,155 and A319 (70 t) 1,050. That is the schedule's Current column for
  aircraft up to 136 t; the 2026 column gives 17 per tonne (1,309 and 1,190).
- ABC (airport building and passenger facility), international departing passenger 155: the schedule's 2027
  column; Current is 130 and 2026 is 145.
- Security 8, boarding bridge 500, VDGS 400, GPU 350: the Current column (2026 would be 9, 559, 447, 391).
- Baggage management and handling system charge 1.6 per passenger, CUTE charge 2 per departing passenger,
  excess parking 462, shared space and check-in counter shared space: on the invoice only, not in the schedule.
So the rates are held as the invoice bills them, from 1 June 2026, with no end date; everything else at the
schedule's Current column. Each line that differs from the 2026 column is flagged for the contract team.

Landing and parking are charged per tonne of MTOW, held as one line per aircraft type: the station picks the line
of the aircraft that landed. Taxes: none set.
Loaded as DRAFT rates; a second contract-team member approves them after checking against the sources.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from . import _table

CONTRACT_REF = "DACO-KFIA-CHARGES-2026-06"
VENDOR = ("DACO", "Dammam Airports Company (DACO)")
CURRENCY = "SAR"
START = date(2026, 6, 1)
INVOICE_KIND = "AIRPORT"
STATION_HINT = "DMM"
SOURCE = "DACO regulated charges, KFIA"
NOTES = ("KFIA Dammam. Rates as billed on DACO's invoice (new agreement from 1 Jun 2026); the schedule of proposed "
         "multi-year charges 2025-2029 differs on several lines (landing, ABC, security, bridge, VDGS, GPU): see each rate's note. "
         "Landing and parking per tonne of MTOW, one line per aircraft type.")

MAIN = "Airport invoice: landing and parking"
PAX = "Airport invoice: passenger charges"
STAND = "Airport invoice: bridge, VDGS and power"
SPACE = "Airport invoice: shared space"
BUS = "Airport invoice: airside bus"
OTHER = "Airport invoice: other services"

INVOICE_ONLY = "on DACO's Sep 2026 invoice; not in the schedule of charges"
NB = {"A319": 70, "A320": 77}


def one(amount):
    return [(amount, None, None, None, None)]


def per_tonne(rate: str, tonnes: int) -> str:
    return str(Decimal(rate) * tonnes)


def billed(schedule_2026: str):
    return {"unclear": f"rate as on DACO's Sep 2026 invoice; the schedule's 2026 column gives {schedule_2026}"}


SERVICES = [
    # The lines of DACO's invoice, in its order.
    ("DACO_LANDING_A320", "p29 landing", "Landing charge A320 (MTOW 77 tonnes x SAR 15)", "per landing", MAIN, None,
     one(per_tonne("15", 77)), billed("17 per tonne = 1,309")),
    ("DACO_LANDING_A319", "p29 landing", "Landing charge A319 (MTOW 70 tonnes x SAR 15)", "per landing", MAIN, None,
     one(per_tonne("15", 70)), billed("17 per tonne = 1,190")),
    ("DACO_EXCESS_PARKING", "invoice", "Excess parking", "as invoiced", MAIN, None, one("462"),
     {"unclear": "rate 462 as on DACO's Sep 2026 invoice; how it is worked out is not stated (parking is per tonne per 8 hours)"}),
    ("DACO_SECURITY_DEP", "p30 security", "Security services, departing passenger", "per departing passenger", PAX, None, one("8"), billed("9")),
    ("DACO_ABC_INTL_DEP", "p29 ABC", "Departure ABC pax (airport building and passenger facility), international", "per departing passenger",
     PAX, None, one("155"), billed("145 (155 is the 2027 column; Current is 130)")),
    ("DACO_PBB_C", "p29 PBB", "PLB passenger loading bridge, code C (A319/A320)", "per 2 hours or part", STAND, None, one("500"),
     {**billed("559"), "up": True}),
    ("DACO_VDGS", "p30 energy", "VDGS video docking guidance system", "per flight", STAND, None, one("400"), billed("447")),
    ("DACO_SHARED_INT_DEP", "invoice", "Shared space, international departure", "as invoiced (type the amount)", SPACE, None, one(None),
     {"unclear": INVOICE_ONLY}),
    ("DACO_SHARED_INT_ARR", "invoice", "Shared space, international arrival", "as invoiced (type the amount)", SPACE, None, one(None),
     {"unclear": INVOICE_ONLY}),
    ("DACO_BAGGAGE_SYSTEM", "invoice", "Baggage management and handling system charge", "per passenger in and out (as invoiced)", PAX, None,
     one("1.6"), {"unclear": INVOICE_ONLY + "; the invoice counts about the arriving and the departing passengers together"}),
    ("DACO_GPU_C", "p30 energy", "Ground power unit (GPU) charge, code C", "per hour or part", STAND, None, one("350"), {**billed("391"), "up": True}),
    ("DACO_CUTE", "invoice", "CUTE charge, departing passenger", "per departing passenger", PAX, None, one("2"), {"unclear": INVOICE_ONLY}),
    ("DACO_CHECKIN_SHARED", "invoice", "Check-in counters shared spaces", "as invoiced (type the amount)", SPACE, None, one(None),
     {"unclear": INVOICE_ONLY}),
    # The rest of the schedule, at its Current column.
    ("DACO_PARKING_A320", "p29 parking", "Parking A320, more than 2 and up to 24 hours (77 t x SAR 10 per 8 hours)", "per 8 hours or part",
     MAIN, None, one(per_tonne("10", 77)), {"up": True, "note": "Current column; 2026 column 11 per tonne"}),
    ("DACO_PARKING_A319", "p29 parking", "Parking A319, more than 2 and up to 24 hours (70 t x SAR 10 per 8 hours)", "per 8 hours or part",
     MAIN, None, one(per_tonne("10", 70)), {"up": True, "note": "Current column; 2026 column 11 per tonne"}),
    ("DACO_PARKING_24_A320", "p29 parking", "Parking A320, beyond 24 hours (77 t x SAR 40 per day)", "per day or part", MAIN, None,
     one(per_tonne("40", 77)), {"up": True, "note": "Current column; 2026 column 45 per tonne"}),
    ("DACO_PARKING_24_A319", "p29 parking", "Parking A319, beyond 24 hours (70 t x SAR 40 per day)", "per day or part", MAIN, None,
     one(per_tonne("40", 70)), {"up": True, "note": "Current column; 2026 column 45 per tonne"}),
    ("DACO_ABC_DOM_DEP", "p29 ABC", "ABC, domestic departing passenger", "per departing passenger", PAX, None, one("25"), {}),
    ("DACO_ABC_INTL_TRF", "p29 ABC", "ABC, international departing passenger (transfer)", "per transfer passenger", PAX, None, one("55"), {}),
    ("DACO_ABC_DOM_TRF", "p29 ABC", "ABC, domestic departing passenger (transfer)", "per transfer passenger", PAX, None, one("13"), {}),
    ("DACO_SECURITY_USUK", "p30 security", "Special security charge (US/UK), departing passenger", "per departing passenger", PAX, None, one("13"), {}),
    ("DACO_BUS_FIRST", "p29 bus", "Airside bus transport, first class (codes C, E, E+, F)", "per flight", BUS, None, one("450"), {}),
    ("DACO_BUS_C", "p29 bus", "Airside bus transport, guest class, code C", "per flight", BUS, None, one("550"), {}),
    ("DACO_BUS_E", "p29 bus", "Airside bus transport, guest class, code E or E+", "per flight", BUS, None, one("750"), {}),
    ("DACO_BUS_F", "p29 bus", "Airside bus transport, guest class, code F", "per flight", BUS, None, one("900"), {}),
    ("DACO_PBB_E", "p29 PBB", "Passenger boarding bridge, code E", "per 2 hours or part", STAND, None, one("650"), {"up": True}),
    ("DACO_PBB_EPLUS", "p29 PBB", "Passenger boarding bridge, code E+", "per 2 hours or part", STAND, None, one("745"), {"up": True}),
    ("DACO_PBB_F", "p29 PBB", "Passenger boarding bridge, code F", "per 2 hours or part", STAND, None, one("1030"), {"up": True}),
    ("DACO_GPU_E", "p30 energy", "Ground power unit (GPU), code E or E+", "per hour or part", STAND, None, one("405"), {"up": True}),
    ("DACO_GPU_F", "p30 energy", "Ground power unit (GPU), code F", "per hour or part", STAND, None, one("780"), {"up": True}),
    ("DACO_PCA_C", "p30 energy", "Pre-conditioned air (PCA), code C", "per hour or part", STAND, None, one("400"), {"up": True}),
    ("DACO_PCA_E", "p30 energy", "Pre-conditioned air (PCA), code E or E+", "per hour or part", STAND, None, one("425"), {"up": True}),
    ("DACO_PCA_F", "p30 energy", "Pre-conditioned air (PCA), code F", "per hour or part", STAND, None, one("850"), {"up": True}),
    ("DACO_FUEL", "p30 energy", "Fuel handling", "per flight", OTHER, None, one("144"), {}),
    ("DACO_BLUE_WATER_C", "p30 additional", "Supplying aircraft with blue water, code C or E", "per aircraft", OTHER, None, one("500"), {}),
    ("DACO_BLUE_WATER_EP", "p30 additional", "Supplying aircraft with blue water, code E+", "per aircraft", OTHER, None, one("650"), {}),
    ("DACO_BLUE_WATER_F", "p30 additional", "Supplying aircraft with blue water, code F", "per aircraft", OTHER, None, one("750"), {}),
    ("DACO_PURE_WATER", "p30 additional", "Supplying aircraft with pure water", "per aircraft", OTHER, None, one("300"), {}),
    ("DACO_WASTE_C", "p30 additional", "Evacuation of solid and liquid waste, code C", "per aircraft", OTHER, None, one("150"), {}),
    ("DACO_WASTE_E", "p30 additional", "Evacuation of solid and liquid waste, code E", "per aircraft", OTHER, None, one("200"), {}),
    ("DACO_WASTE_EPLUS", "p30 additional", "Evacuation of solid and liquid waste, code E+", "per aircraft", OTHER, None, one("250"), {}),
    ("DACO_WASTE_F", "p30 additional", "Evacuation of solid and liquid waste, code F", "per aircraft", OTHER, None, one("300"), {}),
    ("DACO_MEDICAL_LIFT", "p30 additional", "Medical lift", "per flight", OTHER, None, one("350"), {}),
]

# The lines of DACO's invoice, in its order: already on every new Dammam flight at quantity 0.
PRESELECTED = ["DACO_LANDING_A320", "DACO_LANDING_A319", "DACO_EXCESS_PARKING", "DACO_SECURITY_DEP", "DACO_ABC_INTL_DEP", "DACO_PBB_C",
               "DACO_VDGS", "DACO_SHARED_INT_DEP", "DACO_SHARED_INT_ARR", "DACO_BAGGAGE_SYSTEM", "DACO_GPU_C", "DACO_CUTE",
               "DACO_CHECKIN_SHARED"]


def apply_order(db: Session) -> None:
    _table.apply_order(db, SERVICES, PRESELECTED, 800, 820)


def upgrade(db: Session, contract, entered_by) -> list[str]:
    return _table.add_missing(db, __import__(__name__, fromlist=["x"]), contract, entered_by)


def summary() -> dict:
    return {"title": "Dammam, DACO airport charges", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": None, "services": len(SERVICES),
            "rates": _table.count_rates(SERVICES), "unclear": sum(1 for s in SERVICES if s[7].get("unclear"))}


def load(db, station, entered_by, demo: bool = False):
    return _table.load(db, __import__(__name__, fromlist=["x"]), station, entered_by, demo)
