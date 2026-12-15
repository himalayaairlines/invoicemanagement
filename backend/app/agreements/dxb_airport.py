"""Dubai International (DXB): the airport invoice of Dubai Airports, Schedule of Charges for passenger and cargo
operations effective 26 March 2023. All amounts in AED, exclusive of VAT (VAT is paid where the law requires it).

How each charge is held:
- Landing, by MTOW: up to 4.5 tonnes AED 16.00 a tonne, 4.5 to 45 tonnes 18.58, over 45 tonnes 20.19. Held as one
  landing line per aircraft type at the whole MTOW times the rate of its band: A319 (70 tonnes) 1,413.30 and
  A320 (77 tonnes) 1,554.63, as on Dubai Airports' invoice.
- Parking, narrow body: free for 1 hour 30 minutes after on-block; then 289 for the first charging hour or part
  and 472 for each further hour or part. Wide body: free 3 hours; 435 an hour for the first 3 charging hours,
  797 after. Each is its own line; enter the chargeable hours.
- PSC 75 per departing passenger, invoiced as PSC 45 + PSCDCAA 15 + PSCDIWAN 15; PSSF 5; PFC 35 per departing
  passenger (the September 2024 invoice shows 45: to be confirmed); API 5 per arriving, departing, transfer or
  transit passenger, invoiced as 4 payable to MOF + 1 payable to DOF.
- Aerobridge occupancy 645 every two hours or part; extra security 300; airport fire service 200.

Loaded as DRAFT rates; a second contract-team member approves them.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from . import _table

CONTRACT_REF = "DXB-SOC-2023-03"
VENDOR = ("DXBAIRPORTS", "Dubai Airports")
CURRENCY = "AED"
START = date(2023, 3, 26)
INVOICE_KIND = "AIRPORT"
STATION_HINT = "DXB"
SOURCE = "Dubai Airports Schedule of Charges 26 Mar 2023"
NOTES = ("Dubai International, passenger and cargo, effective 26 Mar 2023. All charges exclusive of VAT. Landing by MTOW: up to "
         "4.5 t AED 16.00/t, 4.5-45 t 18.58/t, over 45 t 20.19/t. Parking narrow body: 1 h 30 free after on-block, 289 first "
         "hour, 472 each further hour or part. Wide body: 3 h free, 435/h for 3 hours, 797 after.")

LANDING = "Airport invoice: landing and parking"
STAND = "Airport invoice: other charges"
PAX = "Airport invoice: passenger charges"
FLEET = {"A319": 70000, "A320": 77000}


def landing_charge(mtow_kg: int) -> Decimal:
    """The whole MTOW in tonnes at the rate of its band."""
    tonnes = Decimal(mtow_kg) / 1000
    rate = Decimal("16.00") if tonnes <= Decimal("4.5") else Decimal("18.58") if tonnes <= 45 else Decimal("20.19")
    return (tonnes * rate).quantize(Decimal("0.01"))


def r(amount):
    return [(amount, None, None, None, None)]


SERVICES = [
    ("DXBA_LANDING_A319", "Landing", "Landing charge A319 (MTOW 70 tonnes x AED 20.19)", "per landing", LANDING, None,
     r(str(landing_charge(FLEET["A319"]))), {}),
    ("DXBA_LANDING_A320", "Landing", "Landing charge A320 (MTOW 77 tonnes x AED 20.19)", "per landing", LANDING, None,
     r(str(landing_charge(FLEET["A320"]))), {}),
    ("DXBA_PARK_NB_FIRST", "Parking", "Parking charge, narrow body, first charging hour (after 1 h 30 free)", "first hour or part", LANDING, None, r("289"), {}),
    ("DXBA_PARK_NB_ADDL", "Parking", "Parking charge, narrow body, each additional hour", "per hour or part", LANDING, None, r("472"), {"up": True}),
    ("DXBA_PARK_WB_FIRST3", "Parking", "Parking charge, wide body, first 3 charging hours (after 3 h free)", "per hour or part", LANDING, None, r("435"), {"up": True}),
    ("DXBA_PARK_WB_ADDL", "Parking", "Parking charge, wide body, each additional hour", "per hour or part", LANDING, None, r("797"), {"up": True}),
    ("DXBA_AEROBRIDGE", "Other charges", "Aerobridge occupancy charge", "per 2 hours or part", STAND, None, r("645"), {"up": True}),
    ("DXBA_PSC", "PSC", "PSC, departing passenger (45 of the AED 75 PSC)", "per departing passenger", PAX, None, r("45"), {}),
    ("DXBA_PSC_DCAA", "PSC", "PSCDCAA, departing passenger (15 of the AED 75 PSC)", "per departing passenger", PAX, None, r("15"), {}),
    ("DXBA_PSC_DIWAN", "PSC", "PSCDIWAN, departing passenger (15 of the AED 75 PSC)", "per departing passenger", PAX, None, r("15"), {}),
    ("DXBA_PSSF", "PSSF", "Passenger security and safety fee (PSSF), departing passenger", "per departing passenger", PAX, None, r("5"), {}),
    ("DXBA_API_MOF", "API", "API fee, payable to MOF (4 of the AED 5 API)", "per passenger", PAX, None, r("4"), {}),
    ("DXBA_API_DOF", "API", "API fee, payable to DOF (1 of the AED 5 API)", "per passenger", PAX, None, r("1"), {}),
    ("DXBA_PFC", "PFC", "Passenger facility fee (PFC), departing (emplaning) passenger", "per departing passenger", PAX, None, r("35"),
     {"unclear": "Schedule of Charges 26 Mar 2023 says AED 35; the September 2024 invoice charges 45"}),
    ("DXBA_SECURITY", "Other charges", "Extra security", "per service", STAND, None, r("300"), {}),
    ("DXBA_SCREENING", "Other charges", "Security screening charge (integrators only)", "per service", STAND, None, r("300"), {}),
    ("DXBA_FIRE", "Other charges", "Airport fire service charge", "per service", STAND, None, r("200"), {}),
]

# The lines charged on a normal turnround: already on every new Dubai flight at quantity 0.
# The lines of Dubai Airports' invoice, in its order: already on every new Dubai flight at quantity 0.
PRESELECTED = ["DXBA_LANDING_A320", "DXBA_LANDING_A319", "DXBA_PARK_NB_FIRST", "DXBA_PSC", "DXBA_PSC_DCAA", "DXBA_PSC_DIWAN",
               "DXBA_PSSF", "DXBA_API_MOF", "DXBA_API_DOF", "DXBA_PFC"]


def apply_order(db: Session) -> None:
    _table.apply_order(db, SERVICES, PRESELECTED, 800, 820)


def upgrade(db: Session, contract, entered_by) -> list[str]:
    return _table.add_missing(db, __import__(__name__, fromlist=["x"]), contract, entered_by)


def summary() -> dict:
    return {"title": "Dubai, Dubai Airports charges", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": None, "services": len(SERVICES),
            "rates": _table.count_rates(SERVICES), "unclear": sum(1 for s in SERVICES if s[7].get("unclear"))}


def load(db, station, entered_by, demo: bool = False):
    return _table.load(db, __import__(__name__, fromlist=["x"]), station, entered_by, demo)
