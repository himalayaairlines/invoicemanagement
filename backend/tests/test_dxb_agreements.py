"""Dubai has two invoices: Dubai Airports' airport invoice and dnata's ground handling invoice."""
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.agreements import dnata_dxb, dxb_airport
from app.models import Contract, FlightLog, FlightService, RateVersion, ServiceType
from app.services.costing import RateBook, cost_flight


def test_tables_are_internally_consistent():
    for mod, n in ((dxb_airport, 17), (dnata_dxb, 210)):
        codes = [s[0] for s in mod.SERVICES]
        assert len(codes) == len(set(codes)) == n and all(len(c) <= 24 for c in codes) and set(mod.PRESELECTED) <= set(codes)
        assert all(len(s[1]) <= 30 and len(s[2]) <= 120 and len(s[3]) <= 60 and len(s[4]) <= 40 for s in mod.SERVICES)
    # Landing on Dubai Airports' invoice: A320 77 t x 20.19 and A319 70 t x 20.19.
    assert dxb_airport.landing_charge(77000) == Decimal("1554.63") and dxb_airport.landing_charge(70000) == Decimal("1413.30")
    assert dxb_airport.landing_charge(4000) == Decimal("64.00") and dxb_airport.landing_charge(40000) == Decimal("743.20")


def test_one_dubai_flight_is_priced_on_both_invoices(world, db):
    station = world.new_station("Asia/Dubai")
    made = []
    try:
        for mod in (dxb_airport, dnata_dxb):
            made.append(mod.load(db, station, world.admin)[0])
        db.flush()
        assert [c.invoice_kind for c in made] == ["AIRPORT", "GROUND_HANDLING"]
        for mod, prefix in ((dxb_airport, "DXBA_"), (dnata_dxb, "DN_")):
            pre = sorted((s for s in db.execute(select(ServiceType).where(ServiceType.preselected.is_(True))).scalars()
                          if s.code.startswith(prefix)), key=lambda s: s.sort_order)
            assert [s.code for s in pre] == mod.PRESELECTED
        airport, dnata = made[0].vendor_id, made[1].vendor_id

        def flight(day, aircraft, services):
            log = FlightLog(station_id=station.id, operating_date=day, flight_number="H9766", movement="DEP", aircraft_reg="",
                            aircraft_type=aircraft, flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False)
            log.services = [FlightService(service_code=c, vendor_id=v, quantity=Decimal(q), not_used=False, note="") for c, v, q in services]
            return log

        oct26 = date(2026, 10, 15)
        services = [("DXBA_LANDING_A320", airport, "1"), ("DXBA_PARK_NB_FIRST", airport, "1"), ("DXBA_PSC", airport, "150"),
                    ("DXBA_PSC_DCAA", airport, "150"), ("DXBA_PSC_DIWAN", airport, "150"), ("DXBA_PSSF", airport, "150"),
                    ("DXBA_API_MOF", airport, "300"), ("DXBA_API_DOF", airport, "300"),
                    ("DN_TURN_A320", dnata, "1"), ("DN_LATE_16", dnata, "1"), ("DN_CANCEL_96H", dnata, "0"), ("DN_ACU_NB", dnata, "1"),
                    ("DN_BRS", dnata, "100"), ("DN_GROUNDED", dnata, "2")]
        book = RateBook(db, station.id, oct26, oct26, include_drafts=True)
        cost = cost_flight(book, flight(oct26, "A320", services))
        assert cost["complete"], cost["problems"]
        by = {g["contract"]: {l["service_code"]: l["amount"] for l in g["lines"]} for g in cost["by_contract"]}
        assert by[dxb_airport.CONTRACT_REF] == {"DXBA_LANDING_A320": "1554.63", "DXBA_PARK_NB_FIRST": "289.00", "DXBA_PSC": "6750.00",
                                                "DXBA_PSC_DCAA": "2250.00", "DXBA_PSC_DIWAN": "2250.00", "DXBA_PSSF": "750.00",
                                                "DXBA_API_MOF": "1200.00", "DXBA_API_DOF": "300.00"}
        d = by[dnata_dxb.CONTRACT_REF]
        # October 2026 is the second contract year: A320 8,163. Late arrival 10% = 816.30 (the invoice's 8,979.30
        # is the turnaround with it); ACU: one half hour is charged as the one-hour minimum, 2 x 485.50.
        assert d["DN_TURN_A320"] == "8163.00" and d["DN_LATE_16"] == "816.30" and d["DN_ACU_NB"] == "971.00"
        assert d["DN_BRS"] == "27.00" and d["DN_GROUNDED"] == "2448.90"
        # The year before and the year after.
        for day, rate in ((date(2025, 1, 10), "7319.00"), (date(2026, 12, 10), "7876.00")):
            b = RateBook(db, station.id, day, day, include_drafts=True)
            assert cost_flight(b, flight(day, "A319", [("DN_TURN_A319", dnata, "1")]))["by_contract"][0]["lines"][0]["amount"] == rate
    finally:
        db.rollback()
        for c in made:
            c = db.get(Contract, c.id)
            if c is not None:
                for r in db.execute(select(RateVersion).where(RateVersion.contract_id == c.id)).scalars():
                    db.delete(r)
                db.delete(c)
        db.commit()
