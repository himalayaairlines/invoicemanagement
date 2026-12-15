"""Kathmandu is invoiced on the departure: services saved on an arrival move to its departure; cargo in stays."""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.models import AuditLog, FlightLog, FlightService, ServiceType, Station, Vendor
from app.services import arrival_services
from app.services.arrival_services import move_to_departures, return_flight_no


def test_flight_numbers_pair_up():
    assert [return_flight_no(f) for f in ("H9765", "H9766", "H9891", "h9892", "XX")] == ["H9766", "H9765", "H9892", "H9891", ""]


def test_services_on_an_arrival_move_to_its_departure(world, db, monkeypatch):
    station = world.new_station("Asia/Kathmandu")
    monkeypatch.setattr(arrival_services, "STATIONS", (station.code,))
    vendor = db.execute(select(Vendor)).scalars().first()
    codes = []
    for code, category in (("ZZ_HANDLING", "Basic handling"), ("ZZ_PUSH", "Ramp"), ("ZZ_CARGO", "Cargo (NAC invoice)")):
        db.add(ServiceType(code=code, name=code, unit="each", category=category, sort_order=990))
        codes.append(code)
    db.flush()
    day = date(2026, 12, 3)

    def flight(number, movement, frm, to, on, services):
        log = FlightLog(station_id=station.id, operating_date=on, flight_number=number, movement=movement, route_from=frm, route_to=to,
                        aircraft_reg="9N-ALM", aircraft_type="A320", status="DRAFT")
        log.services = [FlightService(service_code=c, vendor_id=vendor.id, quantity=Decimal(q)) for c, q in services]
        db.add(log)
        return log

    here = station.code
    dep = flight("H9765", "DEP", here, "DXB", day - timedelta(days=1), [("ZZ_CARGO", "700")])
    arr = flight("H9766", "ARR", "DXB", here, day, [("ZZ_HANDLING", "1"), ("ZZ_PUSH", "2"), ("ZZ_CARGO", "1100")])
    lone = flight("H9892", "ARR", "KUL", here, day, [("ZZ_HANDLING", "1"), ("ZZ_CARGO", "1500")])       # no departure recorded
    both_dep = flight("H9775", "DEP", here, "LXA", day, [("ZZ_HANDLING", "1")])
    both_arr = flight("H9776", "ARR", "LXA", here, day, [("ZZ_HANDLING", "1")])                          # both legs have it
    db.flush()
    try:
        done = move_to_departures(db, world.admin)
        assert done == {"flights": 1, "services": 2, "no_departure": 1, "kept": 1}
        db.flush()
        for log in (dep, arr, lone, both_dep, both_arr):
            db.refresh(log)
        on = lambda log: {s.service_code: str(s.quantity.normalize()) for s in log.services}
        assert on(arr) == {"ZZ_CARGO": "1.1E+3"} and on(dep) == {"ZZ_HANDLING": "1", "ZZ_PUSH": "2", "ZZ_CARGO": "7E+2"}
        assert on(lone) == {"ZZ_HANDLING": "1", "ZZ_CARGO": "1.5E+3"} and on(both_arr) == {"ZZ_HANDLING": "1"}
        assert arr.status == dep.status == "DRAFT" and arr.version == 2 and dep.version == 2
        entry = db.execute(select(AuditLog).where(AuditLog.action == "flight.services_moved", AuditLog.entity_id == str(arr.id))).scalar_one()
        assert entry.detail["services"] == ["ZZ_HANDLING 1", "ZZ_PUSH 2"] and entry.detail["departure"] == "H9765"
        # Running it again changes nothing.
        assert move_to_departures(db, world.admin) == {"flights": 0, "services": 0, "no_departure": 1, "kept": 1}
    finally:
        db.rollback()
