"""A rate's from and to dates: after the last rate ends, flights use it until a new rate is entered; entering the
new rate with its from date re-prices those flights by itself."""
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.models import Contract, FlightLog, FlightService, RateVersion, ServiceType, Vendor
from app.services.costing import RateBook, cost_flight


def test_last_rate_is_used_until_the_new_one_is_entered(world, db):
    station = world.new_station("Asia/Kathmandu")
    vendor = Vendor(code="ZZCARRY", name="Carry forward test")
    db.add(vendor)
    db.add(ServiceType(code="ZZ_CARRY_TURN", name="Turnaround", unit="per turn", category="Basic handling", sort_order=990))
    db.flush()
    contract = Contract(vendor_id=vendor.id, station_id=station.id, reference="ZZ-CARRY-1", currency="USD",
                        valid_from=date(2026, 1, 1), valid_to=date(2026, 12, 31))
    db.add(contract)
    db.flush()

    def rate(amount, start, end):
        rv = RateVersion(contract_id=contract.id, service_code="ZZ_CARRY_TURN", unit_rate=Decimal(amount), effective_from=start,
                         effective_to=end, status="APPROVED", created_by=world.admin.id, approved_by=world.agent.id,
                         approved_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc))
        db.add(rv)
        db.flush()
        return rv

    def price(on):
        log = FlightLog(station_id=station.id, operating_date=on, flight_number="H9001", movement="DEP", aircraft_reg="",
                        aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False)
        log.services = [FlightService(service_code="ZZ_CARRY_TURN", vendor_id=vendor.id, quantity=Decimal(1))]
        cost = cost_flight(RateBook(db, station.id, on, on), log)
        line = cost["by_contract"][0]["lines"][0] if cost["by_contract"] else None
        return (line["amount"], line["carried_from"]) if line else (None, cost["problems"])

    try:
        rate("1000", date(2026, 1, 1), date(2026, 12, 31))
        assert price(date(2026, 6, 1)) == ("1000.00", "")
        # January 2027: the 2026 rate (and contract) has ended and nothing newer is entered: the last rate is used.
        assert price(date(2027, 1, 15)) == ("1000.00", "2026-12-31")
        # In February the 2027 rate arrives, from 1 January: January is re-priced by itself.
        rate("1100", date(2027, 1, 1), date(2027, 12, 31))
        contract.valid_to = date(2027, 12, 31)
        db.flush()
        assert price(date(2027, 1, 15)) == ("1100.00", "")
        assert price(date(2026, 12, 20)) == ("1000.00", "")
        assert price(date(2028, 2, 1)) == ("1100.00", "2027-12-31")
    finally:
        db.rollback()
