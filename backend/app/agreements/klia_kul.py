"""Kuala Lumpur International Airport (KUL), Terminal 1: the airport invoice of Malaysia Airports (KLIA).

Sources:
- MAHB letter MAHB/R&P/600/3.1 Jld. 8 of 20 May 2024, "Revision of Aviation Service Charges" (P.U. (A) 115):
  passenger service charge, landing and parking, 1 June 2024 to 31 December 2026.
- MAHB "2026 briefing on non regulated airport charges", 15 December 2025: check-in counter (CIC), passenger
  boarding bridge (PBB) and the new passenger bus transport (PBT) charge, from 1 March 2026.
- The station's KLIA invoice summary (8 to 14 Nov 2026): which lines are billed, and the security guard lines.

How each charge is held:
- Landing: a fixed minimum for the weight band plus an amount for each 500 kg above the bottom of the band.
  Held as one landing line per aircraft type, as on the invoice: A320 (77,000 kg) 946.61 and A319 (70,000 kg)
  850.99 in 2026 (509.49 + 6.83 x 64, and x 50). The station picks the line of the aircraft that landed.
- Parking: the invoice's rate, 122.85 = 0.91 x 135 units of 10 square metres (A320). To be confirmed.
- PSC: RM 73 per departing international passenger at Terminal 1, billed as PSC 62 + additional PSC 5 + PSSC 6.
- Nothing is published after 31 December 2026 for landing, parking and PSC.

Loaded as DRAFT rates; a second contract-team member approves them after checking against the sources.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from . import _table

CONTRACT_REF = "MAHB-KLIA-CHARGES-2024-06"
VENDOR = ("MAHB", "Malaysia Airports (KLIA)")
CURRENCY = "MYR"
START = date(2024, 6, 1)
INVOICE_KIND = "AIRPORT"
STATION_HINT = "KUL"
SOURCE = "MAHB charges"
NOTES = ("KLIA Terminal 1. Aviation service charges of 1 Jun 2024 (landing, parking, PSC) run to 31 Dec 2026; nothing is "
         "published after that. Check-in counter and boarding bridge revised from 1 Mar 2026; passenger bus charge new from "
         "that date. Landing = fixed minimum of the weight band + an amount per 500 kg above the bottom of the band.")

LANDING = "Airport invoice: landing and parking"
STAND = "Airport invoice: aerobridge and counters"
PAX = "Airport invoice: passenger charges"
SECURITY = "Airport invoice: security guard"

Y24, Y25, Y26 = (date(2024, 6, 1), date(2024, 12, 31)), (date(2025, 1, 1), date(2025, 12, 31)), (date(2026, 1, 1), date(2026, 12, 31))
# (bottom of the band kg, top kg, fixed minimum, for each 500 kg) per period
LANDING_TABLE = {
    Y24: [(0, 5000, "0", "4.17"), (5000, 45000, "41.69", "5.56"), (45000, 90000, "486.36", "6.52"),
          (90000, 135000, "1073.21", "7.38"), (135000, None, "1737.02", "7.91")],
    Y25: [(0, 5000, "0", "4.26"), (5000, 45000, "42.65", "5.69"), (45000, 90000, "497.55", "6.67"),
          (90000, 135000, "1097.89", "7.55"), (135000, None, "1776.97", "8.09")],
    Y26: [(0, 5000, "0", "4.37"), (5000, 45000, "43.67", "5.82"), (45000, 90000, "509.49", "6.83"),
          (90000, 135000, "1124.24", "7.73"), (135000, None, "1819.62", "8.29")],
}
PARKING_UNITS = 135                  # A320: units of 10 square metres, from the invoice (122.85 / 0.91)
PARKING_SPACE = {Y24: "0.87", Y25: "0.89", Y26: "0.91"}
PSC_FROM, PSC_TO = date(2024, 6, 1), date(2026, 12, 31)
NEW = date(2026, 3, 1)               # revised non-regulated charges
OLD_TO = date(2026, 2, 28)


def landing_charge(mtow_kg: int, on: date) -> Decimal:
    """Fixed minimum of the band + the amount for each 500 kg (or part) above the bottom of the band."""
    for (start, end), bands in LANDING_TABLE.items():
        if start <= on <= end:
            for lo, hi, fixed, per in bands:
                if mtow_kg > lo and (hi is None or mtow_kg <= hi):
                    return Decimal(fixed) + Decimal(per) * (-(-(mtow_kg - lo) // 500))
    raise ValueError(f"no landing charge published for {on}")


def _landing_versions(mtow_kg: int):
    return [(str(landing_charge(mtow_kg, start)), start, end, None, None) for (start, end) in LANDING_TABLE]


def _parking_versions():
    return [(str(Decimal(rate) * PARKING_UNITS), start, end, None, None) for (start, end), rate in PARKING_SPACE.items()]


def _two(old: str, new: str):
    return [(old, START, OLD_TO, None, None), (new, NEW, None, None, None)]


def _psc(amount: str):
    return [(amount, PSC_FROM, PSC_TO, None, None)]


PICTURE = "on the station's KLIA invoice summary; the unit is not stated"
SERVICES = [
    # A landing charge for each aircraft type, worked out from its MTOW: the station records the one that landed.
    ("KLIA_LANDING_A319", "letter para 5", "Landing charge A319 (MTOW 70,000 kg)", "per landing", LANDING, None, _landing_versions(70000),
     {"note": "fixed minimum + per 500 kg above the band floor, MTOW 70,000 kg"}),
    ("KLIA_LANDING_A320", "letter para 5", "Landing charge A320 (MTOW 77,000 kg)", "per landing", LANDING, None, _landing_versions(77000),
     {"note": "fixed minimum + per 500 kg above the band floor, MTOW 77,000 kg"}),
    ("KLIA_PARKING", "letter para 6", "Parking charge", "per period, as invoiced", LANDING, None, _parking_versions(),
     {"unclear": "0.91 x 135 units of 10 sq m (A320) as on the invoice; the 12-hour element (1.12) and the A319 area are not confirmed"}),
    ("KLIA_PBB", "briefing (2)", "Aerobridge usage charge (first 3 hours)", "per bridge, first 3 hours", STAND, None, _two("85", "161"), {}),
    ("KLIA_PBB_HOUR", "briefing (2)", "Aerobridge usage charge, each subsequent hour", "per hour or part", STAND, None, _two("30", "161"), {"up": True}),
    ("KLIA_CIC", "briefing (1)", "Check-in counter charge (aircraft of 131 to 200 seats)", "per counter, as invoiced", STAND, None, _two("41.75", "79.10"), {}),
    ("KLIA_CIC_130", "briefing (1)", "Check-in counter charge (aircraft of 71 to 130 seats)", "per counter, as invoiced", STAND, None, _two("36.5", "69.20"), {}),
    ("KLIA_PBT_NB", "briefing (3)", "Passenger bus transport (PBT), narrow body", "per use (unit not stated)", STAND, None,
     [("128.35", NEW, None, None, None)], {"unclear": "unit not stated; one slide of the briefing shows 128.85"}),
    ("KLIA_PSC", "letter para 3", "Passenger service charge (PSC), international departure", "per departing passenger", PAX, None, _psc("62"),
     {"note": "RM 73 at Terminal 1 = PSC 62 + additional PSC 5 + PSSC 6"}),
    ("KLIA_PSC_ADDL", "letter para 3", "Additional PSC", "per departing passenger", PAX, None, _psc("5"), {}),
    ("KLIA_PSSC", "letter para 3", "Passenger security service charge (PSSC)", "per departing passenger", PAX, None, _psc("6"), {}),
    ("KLIA_PSC_TRF_INTL", "letter para 3 iv", "Transfer PSC, international destination from an international origin (PSSC included)",
     "per transfer passenger", PAX, None, _psc("42"), {}),
    ("KLIA_PSC_TRF_DOM", "letter para 3 iv", "Transfer PSC, international destination from a domestic origin (PSSC included)",
     "per transfer passenger", PAX, None, _psc("7"), {}),
    ("KLIA_FASS_GUARD", "invoice", "FASS (APSS): baggage/hold guard/aero step guard", "as invoiced (unit not stated)", SECURITY, None,
     [("47.99", date(2026, 1, 1), None, None, None)], {"unclear": PICTURE}),
    ("KLIA_FASS_GUARD_75", "invoice", "FASS (APSS): baggage/hold guard/aero step guard (rate 75)", "as invoiced (unit not stated)", SECURITY, None,
     [("75", date(2026, 1, 1), None, None, None)], {"unclear": PICTURE}),
]

# The lines of the station's KLIA invoice, in its order: already on every new Kuala Lumpur flight at quantity 0.
PRESELECTED = ["KLIA_LANDING_A319", "KLIA_LANDING_A320", "KLIA_PARKING", "KLIA_PBB", "KLIA_CIC", "KLIA_PSC", "KLIA_PSC_ADDL", "KLIA_PSSC",
               "KLIA_FASS_GUARD", "KLIA_FASS_GUARD_75"]


OLD_LANDING = "KLIA_LANDING"
LANDING_CODES = {"A319": "KLIA_LANDING_A319", "A320": "KLIA_LANDING_A320"}


def apply_order(db: Session) -> None:
    _table.apply_order(db, SERVICES, PRESELECTED, 700, 720)


def upgrade(db: Session, contract, entered_by) -> list[str]:
    """Bring a contract loaded from an earlier version up to date: a landing charge for the A319 and one for the A320
    in place of the single weight-banded landing line. Flights that recorded the old line keep their landing under
    their aircraft's line (by type, else by the MTOW recorded on the flight; A320 when neither is known)."""
    from sqlalchemy import select
    from ..models import FlightLog, FlightService, RateVersion, ServiceType
    done = _table.add_missing(db, __import__(__name__, fromlist=["x"]), contract, entered_by)
    moved = 0
    for fs in db.execute(select(FlightService).where(FlightService.service_code == OLD_LANDING)).scalars().all():
        log = db.get(FlightLog, fs.flight_log_id)
        new = LANDING_CODES.get(getattr(log, "aircraft_type", None) or "")
        if new is None:
            mtow = getattr(log, "mtow_kg", None)
            new = LANDING_CODES["A319"] if mtow and mtow <= 70000 else LANDING_CODES["A320"]
        has_new = db.execute(select(FlightService).where(FlightService.flight_log_id == fs.flight_log_id,
                                                         FlightService.service_code == new)).scalars().first()
        if has_new is None:
            fs.service_code = new
        else:
            db.delete(fs)
        moved += 1
    db.flush()
    if moved:
        done.append(f"landing line of {moved} recorded flight(s) moved to the A319/A320 landing charge")
    withdrawn = 0
    for rv in db.execute(select(RateVersion).where(RateVersion.contract_id == contract.id, RateVersion.service_code == OLD_LANDING,
                                                   RateVersion.status != "RETIRED")).scalars().all():
        if rv.status == "DRAFT":
            db.delete(rv)
        else:
            rv.status = "RETIRED"
        withdrawn += 1
    db.flush()
    st = db.get(ServiceType, OLD_LANDING)
    if st is not None:
        if db.execute(select(RateVersion.id).where(RateVersion.service_code == OLD_LANDING)).first() is None:
            db.delete(st)
        else:
            st.preselected = False
        db.flush()
    if withdrawn:
        done.append("single landing rate withdrawn")
    return done


def summary() -> dict:
    return {"title": "Kuala Lumpur, KLIA airport charges", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": None, "services": len(SERVICES),
            "rates": _table.count_rates(SERVICES), "unclear": sum(1 for s in SERVICES if s[7].get("unclear"))}


def load(db, station, entered_by, demo: bool = False):
    return _table.load(db, __import__(__name__, fromlist=["x"]), station, entered_by, demo)
