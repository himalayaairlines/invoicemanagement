"""Dhaka (DAC): CAAB passenger fees in US dollars. See caab_dac for the source and how they are held."""
from datetime import date

from sqlalchemy.orm import Session

from . import _table
from .caab_dac import apply, note

CONTRACT_REF = "CAAB-DAC-TAX-USD"
VENDOR = ("CAAB-USD", "Civil Aviation Authority of Bangladesh (CAAB), fees in USD")
CURRENCY = "USD"
START = date(2020, 8, 16)
INVOICE_KIND = "AIRPORT"
STATION_HINT = "DAC"
SOURCE = "DAC APT TAXES sheet; CAAB bill for airport development fee & security fee (Sep 2026)"
NOTES = ("CAAB passenger fees in USD on departures from Dhaka (tickets/travel on or after 16 Aug 2020), per fee-paying "
         "passenger: P7 airport development fee 5 (SAARC) / 10 (outside SAARC), P8 passenger security fee 6 (SAARC) / 10 "
         "(outside SAARC), as CAAB bills them (Sep 2026 bill); infants pay them. E5 VAT 15% on P7 and on P8.")
CAT = "Airport invoice: CAAB fees (USD)"
ORDER = (1140, 1160)


def one(amount):
    return [(amount, None, None, None, None)]


SERVICES = [
    # SAARC (point-to-point) passengers and infants, and passengers outside SAARC (connecting at KTM): CAAB's bill
    # charges them differently (Sep 2026: 115 x 11 + 16 x 20 = USD 1,585 on H9-679 of 16 Sep).
    ("CAAB_P7", "P7", "P7 airport development fee, SAARC", "per SAARC passenger (point-to-point, with infants)", CAT, None, one("5"), note("P7")),
    ("CAAB_P7_NS", "P7", "P7 airport development fee, outside SAARC", "per passenger outside SAARC (connecting)", CAT, None, one("10"), note("P7")),
    ("CAAB_P8", "P8", "P8 passenger security fee, SAARC", "per SAARC passenger (point-to-point, with infants)", CAT, None, one("6"), note("P8")),
    ("CAAB_P8_NS", "P8", "P8 passenger security fee, outside SAARC", "per passenger outside SAARC (connecting)", CAT, None, one("10"), note("P8")),
    # E5 VAT is worked out on every flight as 15% of P7 and of P8, and shown as VAT under the gross total.
    ("CAAB_E5_P7", "E5", "E5 VAT 15% on the airport development fee P7", "15% of P7 (worked out)", CAT, None, [],
     {**note("E5"), "percent": ("15", "CAAB_P7,CAAB_P7_NS")}),
    ("CAAB_E5_P8", "E5", "E5 VAT 15% on the passenger security fee P8", "15% of P8 (worked out)", CAT, None, [],
     {**note("E5"), "percent": ("15", "CAAB_P8,CAAB_P8_NS")}),
]
PRESELECTED = ["CAAB_P7", "CAAB_P7_NS", "CAAB_P8", "CAAB_P8_NS"]


def apply_order(db: Session) -> None:
    apply(db, __import__(__name__, fromlist=["x"]))


def upgrade(db: Session, contract, entered_by) -> list[str]:
    mod = __import__(__name__, fromlist=["x"])
    return _table.refresh_rates(db, mod, contract, entered_by) + _table.add_missing(db, mod, contract, entered_by)


def summary() -> dict:
    return {"title": "Dhaka, CAAB fees (USD)", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": None, "services": len(SERVICES),
            "rates": _table.count_rates(SERVICES), "unclear": 0}


def load(db, station, entered_by, demo: bool = False):
    return _table.load(db, __import__(__name__, fromlist=["x"]), station, entered_by, demo)
