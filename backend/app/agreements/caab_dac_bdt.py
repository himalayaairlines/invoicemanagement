"""Dhaka (DAC): CAAB passenger taxes in Bangladesh taka. See caab_dac for how they are held.

Rates from the station's corrected sheet (DAC_CAAB_TAX1.xlsx, 10 Dec 2026):
- OW travel tax, by destination and date of travel: to SAARC countries (Nepal) BDT 500 up to 17 Jan 2025 and
  BDT 1,000 from 18 Jan 2025; domestic 500 / 700; other Asian countries 2,000 / 2,500; Europe, USA and the rest of
  the world 3,000 / 4,000.
- FATT (UT) international travel tax, by the farthest destination: area 3 (SAARC, Nepal) BDT 2,000; area 2 (rest
  of the world) 4,000; area 1 (Americas, Europe, Africa, Australia, China, Japan ...) 6,000. Children 5-11 years
  pay 50%.
- BD embarkation 500 and E5, VAT 15% on BD (75): unchanged.
The first sheet held OW at 3,000 and FATT at 6,000 (the area-1 figures); those rates are corrected on start."""
from datetime import date

from sqlalchemy.orm import Session

from . import _table
from .caab_dac import apply, note

CONTRACT_REF = "CAAB-DAC-TAX-BDT"
VENDOR = ("CAAB", "Civil Aviation Authority of Bangladesh (CAAB), taxes in BDT")
CURRENCY = "BDT"
START = date(2020, 8, 16)
INVOICE_KIND = "AIRPORT"
STATION_HINT = "DAC"
SOURCE = "DAC APT TAXES sheet"
NOTES = ("CAAB passenger taxes in BDT on departures from Dhaka. To SAARC countries: OW 500 (travel up to 17 Jan 2025) / "
         "1,000 (from 18 Jan 2025), FATT 2,000 (children 5-11: 50%), BD embarkation 500, E5 VAT 15% on BD (75). "
         "Per departing passenger; exemptions in each rate's note.")
CAT = "Airport invoice: CAAB taxes (BDT)"
ORDER = (1100, 1120)


def one(amount):
    return [(amount, None, None, None, None)]


OLD, NEW = (date(2020, 8, 16), date(2025, 1, 17)), (date(2025, 1, 18), None)


def by_date(before: str, after: str):
    """Travel up to 17 Jan 2025, and from 18 Jan 2025."""
    return [(before, *OLD, None, None), (after, *NEW, None, None)]


SERVICES = [
    # Point-to-point passengers (Dhaka-Kathmandu only) pay the SAARC rates; passengers connecting at Kathmandu to the
    # Middle East pay the rates of their farthest destination: OW to Asia other than SAARC, FATT area 2.
    ("CAAB_OW", "OW", "OW travel tax, SAARC: point-to-point passengers (DAC-KTM)", "per point-to-point passenger", CAT, None,
     by_date("500", "1000"), note("OW")),
    ("CAAB_OW_ASIA", "OW", "OW travel tax, Asia other than SAARC: passengers connecting via KTM", "per connecting passenger", CAT,
     None, by_date("2000", "2500"), note("OW")),
    ("CAAB_FATT", "FATT (UT)", "FATT area 3 (SAARC): point-to-point passengers (DAC-KTM)", "per point-to-point passenger", CAT, None,
     one("2000"), note("FATT")),
    ("CAAB_FATT_AREA2", "FATT (UT)", "FATT area 2: passengers connecting via KTM (Middle East)", "per connecting passenger", CAT, None,
     one("4000"), note("FATT")),
    ("CAAB_BD", "BD", "BD bill for embarkation, international", "per departing passenger", CAT, None, one("500"), note("BD")),
    # E5 VAT is worked out on every flight as 15% of BD, and shown as VAT under the gross total.
    ("CAAB_E5_BD", "E5", "E5 VAT 15% on the embarkation fee BD", "15% of BD (worked out)", CAT, None, [],
     {**note("E5"), "percent": ("15", "CAAB_BD")}),
    # The other destinations of the same taxes.
    ("CAAB_FATT_CHILD", "FATT (UT)", "FATT area 3 (SAARC), child 5-11 years (50% of adult)", "per child", CAT, None, one("1000"),
     note("FATT")),
    ("CAAB_FATT_AREA1", "FATT (UT)", "FATT, area 1 (Americas, Europe, Africa, Australia, NZ, China, Japan, Korea ...)",
     "per passenger", CAT, None, one("6000"), note("FATT")),
    ("CAAB_OW_DOM", "OW", "OW travel tax, domestic departure", "per passenger", CAT, None, by_date("500", "700"), note("OW")),
    ("CAAB_OW_WORLD", "OW", "OW travel tax, departure to Europe, USA and the rest of the world", "per passenger", CAT, None,
     by_date("3000", "4000"), note("OW")),
]
PRESELECTED = ["CAAB_OW", "CAAB_OW_ASIA", "CAAB_FATT", "CAAB_FATT_AREA2", "CAAB_BD"]


def apply_order(db: Session) -> None:
    apply(db, __import__(__name__, fromlist=["x"]))


def upgrade(db: Session, contract, entered_by) -> list[str]:
    mod = __import__(__name__, fromlist=["x"])
    return _table.refresh_rates(db, mod, contract, entered_by) + _table.add_missing(db, mod, contract, entered_by)


def summary() -> dict:
    return {"title": "Dhaka, CAAB taxes (BDT)", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": None, "services": len(SERVICES),
            "rates": _table.count_rates(SERVICES), "unclear": 0}


def load(db, station, entered_by, demo: bool = False):
    return _table.load(db, __import__(__name__, fromlist=["x"]), station, entered_by, demo)
