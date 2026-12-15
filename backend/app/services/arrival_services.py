"""Kathmandu's invoice is for the departing flight: every service belongs on the departure, and the arrival
carries only the cargo it brought in. Services already saved on an arrival are moved onto its departure."""
import re
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import audit
from ..models import FlightLog, FlightService, ServiceType, Station, User

STATIONS = ("KTM", "PHH")
DAYS_BEFORE = 2          # the departure leaves on the arrival's day or up to two days earlier


def return_flight_no(flight: str) -> str:
    """H9 flight numbers pair up: the return of H9757 is H9758, and of H9758 is H9757."""
    m = re.match(r"^([A-Z0-9]{2})(\d+)([A-Z]?)$", flight.strip().upper())
    if not m:
        return ""
    n = int(m.group(2))
    return f"{m.group(1)}{str(n + 1 if n % 2 else n - 1).zfill(len(m.group(2)))}{m.group(3)}"


def move_to_departures(db: Session, actor: User | None) -> dict[str, int]:
    """Move every non-cargo service of a saved arrival onto the paired departure (paired flight number, sector
    reversed, same station, leaving on the arrival's day or up to two days before). Cargo stays on the arrival.
    A service the departure already has with a quantity is left where it is. Each move is in the audit log."""
    out = {"flights": 0, "services": 0, "no_departure": 0, "kept": 0}
    cargo = {s.code for s in db.execute(select(ServiceType)).scalars() if s.category.startswith("Cargo")}
    for station in db.execute(select(Station).where(Station.code.in_(STATIONS), Station.is_demo.is_(False))).scalars():
        arrivals = db.execute(select(FlightLog).where(FlightLog.station_id == station.id, FlightLog.movement == "ARR")
                              .order_by(FlightLog.operating_date)).scalars().all()
        for arr in arrivals:
            misplaced = [fs for fs in arr.services if fs.service_code not in cargo]
            if not misplaced:
                continue
            pair = return_flight_no(arr.flight_number)
            dep = db.execute(select(FlightLog).where(
                FlightLog.station_id == station.id, FlightLog.movement == "DEP", FlightLog.flight_number == pair,
                FlightLog.operating_date <= arr.operating_date, FlightLog.operating_date >= arr.operating_date - timedelta(days=DAYS_BEFORE),
                FlightLog.route_to == arr.route_from).order_by(FlightLog.operating_date.desc())).scalars().first() if pair else None
            if dep is None:
                out["no_departure"] += 1
                continue
            moved: list[str] = []
            for fs in misplaced:
                same = next((x for x in dep.services if x.service_code == fs.service_code and x.vendor_id == fs.vendor_id), None)
                if same is not None and (same.quantity > 0 or same.not_used):
                    if fs.quantity > 0 or fs.not_used:
                        out["kept"] += 1          # both legs have it: nothing is guessed
                        continue
                    arr.services.remove(fs)       # an empty line on the arrival just goes
                    continue
                if same is not None:              # the departure has it at 0: it takes the arrival's entry
                    same.quantity, same.not_used, same.note, same.amount_override = fs.quantity, fs.not_used, fs.note, fs.amount_override
                    arr.services.remove(fs)
                else:
                    arr.services.remove(fs)
                    db.flush()
                    dep.services.append(FlightService(service_code=fs.service_code, vendor_id=fs.vendor_id, quantity=fs.quantity,
                                                      not_used=fs.not_used, note=fs.note, amount_override=fs.amount_override))
                if fs.quantity > 0 or fs.not_used:
                    moved.append(f"{fs.service_code} {Decimal(fs.quantity).normalize():f}")
            db.flush()
            if moved:
                arr.version += 1
                dep.version += 1
                out["flights"] += 1
                out["services"] += len(moved)
                audit(db, actor, "flight.services_moved", "flight_log", arr.id, station.id, arrival=arr.flight_number,
                      departure=dep.flight_number, date=arr.operating_date.isoformat(), departure_id=str(dep.id), services=moved,
                      reason="Kathmandu is invoiced on the departure; the arrival keeps cargo in only")
    db.flush()
    return out
