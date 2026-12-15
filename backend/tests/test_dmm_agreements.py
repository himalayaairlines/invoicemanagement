"""Dammam has two invoices: DACO's airport invoice and Saudi Ground Services' ground handling invoice."""
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.agreements import daco_dmm, sgs_dmm
from app.models import Contract, FlightLog, FlightService, RateVersion, ServiceType
from app.services.costing import RateBook, cost_flight


def test_tables_are_internally_consistent():
    for mod in (daco_dmm, sgs_dmm):
        codes = [s[0] for s in mod.SERVICES]
        assert len(codes) == len(set(codes)) and all(len(c) <= 24 for c in codes)
        assert set(mod.PRESELECTED) <= set(codes) and len(mod.PRESELECTED) == len(set(mod.PRESELECTED))
        assert all(len(s[1]) <= 30 and len(s[2]) <= 120 and len(s[3]) <= 60 and len(s[4]) <= 40 for s in mod.SERVICES), \
            [s[0] for s in mod.SERVICES if len(s[1]) > 30 or len(s[2]) > 120 or len(s[3]) > 60 or len(s[4]) > 40]
    # The invoices' own lines are first, in the invoices' order.
    assert daco_dmm.PRESELECTED[:2] == ["DACO_LANDING_A320", "DACO_LANDING_A319"]
    assert sgs_dmm.PRESELECTED[:2] == ["SGS_TURN_NIGHT", "SGS_TURN"]


def test_one_dammam_flight_is_priced_on_both_invoices(world, db):
    station = world.new_station("Asia/Riyadh")
    made = []
    try:
        for mod in (daco_dmm, sgs_dmm):
            made.append(mod.load(db, station, world.admin)[0])
        db.flush()
        assert [c.invoice_kind for c in made] == ["AIRPORT", "GROUND_HANDLING"]
        for prefix, mod in (("DACO_", daco_dmm), ("SGS_", sgs_dmm)):
            pre = sorted((s for s in db.execute(select(ServiceType).where(ServiceType.preselected.is_(True))).scalars()
                          if s.code.startswith(prefix)), key=lambda s: s.sort_order)
            assert [s.code for s in pre] == mod.PRESELECTED
        daco, sgs = made[0].vendor_id, made[1].vendor_id

        def flight(day, services):
            log = FlightLog(station_id=station.id, operating_date=day, flight_number="H9851", movement="DEP", aircraft_reg="",
                            aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False)
            log.services = [FlightService(service_code=c, vendor_id=v, quantity=Decimal(q), not_used=False, note="") for c, v, q in services]
            return log

        def amounts(day, services):
            book = RateBook(db, station.id, day, day, include_drafts=True)
            cost = cost_flight(book, flight(day, services))
            assert cost["complete"], cost["problems"]
            return {line["service_code"]: line["amount"] for g in cost["by_contract"] for line in g["lines"]}

        sep = date(2026, 9, 10)
        # Rates of DACO's September 2026 invoice.
        assert amounts(sep, [("DACO_LANDING_A320", daco, "1"), ("DACO_LANDING_A319", daco, "1"), ("DACO_SECURITY_DEP", daco, "162"),
                             ("DACO_ABC_INTL_DEP", daco, "162"), ("DACO_PBB_C", daco, "1"), ("DACO_VDGS", daco, "1"),
                             ("DACO_BAGGAGE_SYSTEM", daco, "300"), ("DACO_GPU_C", daco, "1"), ("DACO_CUTE", daco, "162")]) == {
            "DACO_LANDING_A320": "1155.00", "DACO_LANDING_A319": "1050.00", "DACO_SECURITY_DEP": "1296.00", "DACO_ABC_INTL_DEP": "25110.00",
            "DACO_PBB_C": "500.00", "DACO_VDGS": "400.00", "DACO_BAGGAGE_SYSTEM": "480.00", "DACO_GPU_C": "350.00", "DACO_CUTE": "324.00"}
        # Rates of SGS's January 2026 invoice: night 6,065.85, day 5,777, excess baggage ticket 23.
        jan = date(2026, 1, 15)
        assert amounts(jan, [("SGS_TURN_NIGHT", sgs, "1"), ("SGS_TURN", sgs, "1"), ("SGS_PUSHBACK", sgs, "1"), ("SGS_TOILET", sgs, "1"),
                             ("SGS_CREW_HANDLING", sgs, "1"), ("SGS_LB_CART", sgs, "9"), ("SGS_EBT", sgs, "266"),
                             ("SGS_DELAY_40", sgs, "1")]) == {
            "SGS_TURN_NIGHT": "6065.85", "SGS_TURN": "5777.00", "SGS_PUSHBACK": "500.00", "SGS_TOILET": "290.00",
            "SGS_CREW_HANDLING": "400.00", "SGS_LB_CART": "4500.00", "SGS_EBT": "6118.00", "SGS_DELAY_40": "2567.38"}
        # Under Annex B.2.1: 6,050 in 2023, then 3% a year; half of it for a technical landing.
        assert amounts(date(2025, 6, 1), [("SGS_TURN", sgs, "1"), ("SGS_TECH_LANDING", sgs, "1")]) == {
            "SGS_TURN": "6418.45", "SGS_TECH_LANDING": "3209.23"}
        assert amounts(date(2023, 6, 1), [("SGS_TURN", sgs, "1")]) == {"SGS_TURN": "6050.00"}
    finally:
        db.rollback()
        for c in made:
            c = db.get(Contract, c.id)
            if c is not None:
                for r in db.execute(select(RateVersion).where(RateVersion.contract_id == c.id)).scalars():
                    db.delete(r)
                db.delete(c)
        db.commit()
