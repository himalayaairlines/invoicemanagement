"""Riyadh (RUH), King Khalid International Airport: the airport invoice of Riyadh Airports Company (RAC).

Source: RAC "Aeronautical & Non-Aeronautical Charges" (charges for aeronautical services, and the cap on charges for
regulated non-aeronautical services, at Riyadh - King Khalid International Airport). The document carries no
effective date: the rates are held from 1 January 2023 with no end date, flagged for the contract team to confirm.

How it is held:
- Landing, per 1,000 kg of MTOW (fractions from 500 kg rounded up), by weight band: 13 up to 5,000 kg, 14 to
  45,000 kg, 15 to 136,000 kg, 17 above. One line per aircraft type, as at the other stations: A320 (77 t) 77 x 15
  = 1,155; A319 (70 t) 70 x 15 = 1,050.
- Parking, after the first 2 hours, SAR 6 per 1,000 kg for every 8 hours up to 24 hours, then SAR 6 per 1,000 kg
  for every 24 hours: A320 462, A319 420. (The same 6 x 77 = 462 is the "excess parking" on the Dammam DACO invoice.)
- ABC per departing passenger: international 160, domestic 25, transfer 65 / 12.50. Security 8 per departing
  passenger, special security to USA/UK 13 more. Exemptions (infants, crew on duty, transit staying on board, sky
  marshals; transfer passengers are exempt from security only) are in the rates' notes.
- Boarding bridge per 2 hours or part, VDGS per arriving flight, GPU and PCA per hour or part, airside bus per trip,
  by aircraft code; the A319/A320 are code C.
- RAC's invoice (lines held first, at the invoice's rates, each flagged where the document differs): landing A320
  1,155; A319 960 (= 64 t x 15, the A319 is held at 70 t); security 8; departure ABC 130 (document 160); ABC
  transfer 55 (document 65); PBB 700 (document 500 per 2 hours); VDGS 600 (document 400); GPU 450 (document 350);
  PCA 400.
- Regulated non-aeronautical: check-in counter shared space 10.50 per counter per hour, baggage handling system 2.50
  per departing bag, CUTE 3.75 per departing passenger. Leases, utilities, staff parking and taxi access are not
  flight charges and are not held.
Loaded as DRAFT rates; a second contract-team member approves them after checking against the document.
"""
from datetime import date

from sqlalchemy.orm import Session

from . import _table

CONTRACT_REF = "RAC-RUH-CHARGES"
VENDOR = ("RAC", "Riyadh Airports Company (RAC)")
CURRENCY = "SAR"
START = date(2023, 1, 1)
INVOICE_KIND = "AIRPORT"
STATION_HINT = "RUH"
SOURCE = "RAC charges, RUH"
NOTES = ("King Khalid Intl, Riyadh. RAC aeronautical and regulated non-aeronautical charges. The document has no effective "
         "date: held from 1 Jan 2023, to be confirmed. Landing and parking per tonne of MTOW, one line per aircraft type.")

MAIN = "Airport invoice: landing and parking"
PAX = "Airport invoice: passenger charges"
STAND = "Airport invoice: bridge, VDGS and power"
BUS = "Airport invoice: airside bus"
OTHER = "Airport invoice: other services"

DATE_UNSTATED = {"unclear": "the RAC document carries no effective date; held from 1 Jan 2023"}
ABC_EXEMPT = ("exempt: general aviation passengers using private aviation facilities, infants, crew on duty, transit "
              "passengers staying on board, sky marshals")
SEC_EXEMPT = ("exempt: infants, crew on duty, transit passengers staying on board, sky marshals; transfer and general "
              "aviation passengers are exempt from the security charge only")


def one(amount):
    return [(amount, None, None, None, None)]


SERVICES = [
    # The lines a Saudi airport invoice bills for an A319/A320 flight, first.
    ("RAC_LANDING_A320", "landing", "Landing charge A320 (MTOW 77 tonnes x SAR 15)", "per landing", MAIN, None, one("1155"),
     {**DATE_UNSTATED, "note": "SAR 15 per 1,000 kg for 45,001-136,000 kg"}),
    ("RAC_LANDING_A319", "landing", "Landing charge A319 (as invoiced: 64 tonnes x SAR 15)", "per landing", MAIN, None, one("960"),
     {"unclear": "960 as on RAC's invoice = 64 t x 15; the A319 is held at 70 t MTOW, which gives 1,050"}),
    ("RAC_PARKING_A320", "parking", "Parking A320, after 2 hours, every 8 hours up to 24 hours (77 t x SAR 6)", "per 8 hours or part",
     MAIN, None, one("462"), {"up": True}),
    ("RAC_PARKING_A319", "parking", "Parking A319, after 2 hours, every 8 hours up to 24 hours (70 t x SAR 6)", "per 8 hours or part",
     MAIN, None, one("420"), {"up": True}),
    ("RAC_SECURITY_DEP", "security", "Security services", "per departing passenger", PAX, None, one("8"),
     {"note": SEC_EXEMPT}),
    ("RAC_ABC_INTL_DEP", "ABC", "Departure ABC pax (international)", "per departing passenger", PAX, None,
     one("130"), {"unclear": "130 as on RAC's invoice; the RAC charges document gives 160", "note": ABC_EXEMPT}),
    ("RAC_ABC_INTL_TRF", "ABC", "ABC transfer (international departing transfer passenger)", "per transfer passenger", PAX, None, one("55"),
     {"unclear": "55 as on RAC's invoice; the RAC charges document gives 65", "note": ABC_EXEMPT}),
    ("RAC_PBB_C", "PBB", "Passenger Boarding Bridges & Docking Service (PBB), code C", "per use (as invoiced)", STAND, None, one("700"),
     {"unclear": "700 as on RAC's invoice; the RAC charges document gives 500 per 2 hours or part for code C"}),
    ("RAC_VDGS", "VDGS", "Visual Docking Guidance System (VDGS)", "per arriving flight", STAND, None, one("600"),
     {"unclear": "600 as on RAC's invoice; the RAC charges document gives 400 per arriving flight"}),
    ("RAC_GPU_C", "energy", "Ground Power Units (GPU), code C", "per hour or part", STAND, None, one("450"),
     {"up": True, "unclear": "450 as on RAC's invoice; the RAC charges document gives 350 per hour for code C"}),
    ("RAC_PCA_C", "energy", "Pre-Conditioned Air (PCA) Services, code C", "per hour or part", STAND, None, one("400"), {"up": True}),
    ("RAC_BAGGAGE_SYSTEM", "non-aero", "Baggage management and handling system charge", "per departing bag", PAX, None, one("2.50"), {}),
    ("RAC_CUTE", "non-aero", "CUTE (common user terminal equipment), departing passenger", "per departing passenger", PAX, None,
     one("3.75"), {}),
    ("RAC_CHECKIN_SHARED", "non-aero", "Check-in counters shared space", "per counter per hour", OTHER, None, one("10.50"), {}),
    # The rest of the schedule.
    ("RAC_PARKING_24_A320", "parking", "Parking A320, beyond 24 hours (77 t x SAR 6 per 24 hours)", "per 24 hours or part", MAIN, None,
     one("462"), {"up": True}),
    ("RAC_PARKING_24_A319", "parking", "Parking A319, beyond 24 hours (70 t x SAR 6 per 24 hours)", "per 24 hours or part", MAIN, None,
     one("420"), {"up": True}),
    ("RAC_SECURITY_USUK", "security", "Special security charge, departing passenger to USA/UK (in addition to SAR 8)",
     "per departing passenger", PAX, None, one("13"), {"note": SEC_EXEMPT}),
    ("RAC_ABC_DOM_DEP", "ABC", "ABC, domestic departing passenger", "per passenger", PAX, None, one("25"), {"note": ABC_EXEMPT}),
    ("RAC_ABC_DOM_TRF", "ABC", "ABC, domestic departing passenger (transfer)", "per transfer passenger", PAX, None, one("12.50"),
     {"note": ABC_EXEMPT}),
    ("RAC_BUS_FIRST", "bus", "Airside bus, first class (codes C, E, E+, F)", "per trip", BUS, None, one("450"), {}),
    ("RAC_BUS_C", "bus", "Airside bus, guest class, code C", "per trip", BUS, None, one("550"), {}),
    ("RAC_BUS_E", "bus", "Airside bus, guest class, code E or E+", "per trip", BUS, None, one("750"), {}),
    ("RAC_BUS_F", "bus", "Airside bus, guest class, code F", "per trip", BUS, None, one("900"), {}),
    ("RAC_PBB_E", "PBB", "Passenger boarding bridge, code E (less than 350 t)", "per 2 hours or part", STAND, None, one("650"), {"up": True}),
    ("RAC_PBB_E350", "PBB", "Passenger boarding bridge, code E (more than 350 t)", "per 2 hours or part", STAND, None, one("745"),
     {"up": True}),
    ("RAC_PBB_F", "PBB", "Passenger boarding bridge, code F", "per 2 hours or part", STAND, None, one("1030"), {"up": True}),
    ("RAC_GPU_E", "energy", "Ground power unit (GPU), code E", "per hour or part", STAND, None, one("405"), {"up": True}),
    ("RAC_GPU_F", "energy", "Ground power unit (GPU), code F", "per hour or part", STAND, None, one("780"), {"up": True}),
    ("RAC_PCA_E", "energy", "Pre-conditioned air (PCA), code E", "per hour or part", STAND, None, one("425"), {"up": True}),
    ("RAC_PCA_F", "energy", "Pre-conditioned air (PCA), code F", "per hour or part", STAND, None, one("850"), {"up": True}),
]

# The lines of RAC's invoice, in its order.
PRESELECTED = ["RAC_LANDING_A320", "RAC_LANDING_A319", "RAC_SECURITY_DEP", "RAC_ABC_INTL_DEP", "RAC_ABC_INTL_TRF", "RAC_PBB_C",
               "RAC_VDGS", "RAC_GPU_C", "RAC_PCA_C"]


def apply_order(db: Session) -> None:
    _table.apply_order(db, SERVICES, PRESELECTED, 1200, 1220)


def upgrade(db: Session, contract, entered_by) -> list[str]:
    mod = __import__(__name__, fromlist=["x"])
    return _table.refresh_rates(db, mod, contract, entered_by) + _table.add_missing(db, mod, contract, entered_by)


def summary() -> dict:
    return {"title": "Riyadh, RAC airport charges", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": None, "services": len(SERVICES),
            "rates": _table.count_rates(SERVICES), "unclear": sum(1 for s in SERVICES if s[7].get("unclear"))}


def load(db, station, entered_by, demo: bool = False):
    return _table.load(db, __import__(__name__, fromlist=["x"]), station, entered_by, demo)
