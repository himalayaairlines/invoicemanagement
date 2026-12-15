"""Riyadh has two invoices: Riyadh Airports Company's airport charges and Saudi Ground Services' ground handling."""
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.agreements import rac_ruh, sgs_ruh
from app.models import Contract, FlightLog, FlightService, RateVersion, ServiceType
from app.services.costing import RateBook, cost_flight
from app.services.flights import station_services


def test_tables_are_internally_consistent():
    for mod in (rac_ruh, sgs_ruh):
        codes = [s[0] for s in mod.SERVICES]
        assert len(codes) == len(set(codes)) and set(mod.PRESELECTED) <= set(codes)
        assert all(len(s[0]) <= 24 and len(s[1]) <= 30 and len(s[2]) <= 120 and len(s[3]) <= 60 and len(s[4]) <= 40 for s in mod.SERVICES)


def test_one_riyadh_flight_on_both_invoices(world, db):
    station = world.new_station("Asia/Riyadh")
    made = []
    try:
        for mod in (rac_ruh, sgs_ruh):
            made.append(mod.load(db, station, world.admin)[0])
        db.flush()
        assert [c.invoice_kind for c in made] == ["AIRPORT", "GROUND_HANDLING"]
        for prefix, mod in (("RAC_", rac_ruh), ("SGR_", sgs_ruh)):
            pre = sorted((s for s in db.execute(select(ServiceType).where(ServiceType.preselected.is_(True))).scalars()
                          if s.code.startswith(prefix)), key=lambda s: s.sort_order)
            assert [s.code for s in pre] == mod.PRESELECTED
        rac, sgs = made[0].vendor_id, made[1].vendor_id

        def amounts(day, services):
            log = FlightLog(station_id=station.id, operating_date=day, flight_number="H9xxx", movement="DEP", aircraft_reg="",
                            aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False)
            log.services = [FlightService(service_code=c, vendor_id=v, quantity=Decimal(q), not_used=False, note="") for c, v, q in services]
            cost = cost_flight(RateBook(db, station.id, day, day, include_drafts=True), log)
            assert cost["complete"], cost["problems"]
            return {line["service_code"]: line["amount"] for g in cost["by_contract"] for line in g["lines"]}

        day = date(2026, 10, 1)
        # RAC's invoice: 4 A320 landings 4,620; security 550 x 8 = 4,400; departure ABC 550 x 130 = 71,500.
        assert amounts(day, [("RAC_LANDING_A320", rac, "4"), ("RAC_LANDING_A319", rac, "1"), ("RAC_SECURITY_DEP", rac, "550"),
                             ("RAC_ABC_INTL_DEP", rac, "550"), ("RAC_ABC_INTL_TRF", rac, "1"), ("RAC_PBB_C", rac, "1"),
                             ("RAC_VDGS", rac, "1"), ("RAC_GPU_C", rac, "1.5"), ("RAC_PCA_C", rac, "1"), ("RAC_PARKING_A320", rac, "2")]) == {
            "RAC_LANDING_A320": "4620.00", "RAC_LANDING_A319": "960.00", "RAC_SECURITY_DEP": "4400.00", "RAC_ABC_INTL_DEP": "71500.00",
            "RAC_ABC_INTL_TRF": "55.00", "RAC_PBB_C": "700.00", "RAC_VDGS": "600.00", "RAC_GPU_C": "900.00", "RAC_PCA_C": "400.00",
            "RAC_PARKING_A320": "924.00"}
        # SGS: 6,050 in 2023, 3% a year; 2026 goes on at the 2025 rate until a new one is entered; 50% and 40% lines.
        assert amounts(date(2023, 5, 1), [("SGR_TURN", sgs, "1")]) == {"SGR_TURN": "6050.00"}
        assert amounts(date(2025, 5, 1), [("SGR_TURN", sgs, "1"), ("SGR_DELAY_40", sgs, "1")]) == {
            "SGR_TURN": "6418.45", "SGR_DELAY_40": "2567.38"}
        # SGS's April 2025 invoice: 9 day handlings 57,766.05; push back, lavatory, water x 9; 2 wheelchairs; 1 ASU; 19 EBT 437.
        apr = amounts(date(2025, 4, 15), [("SGR_TURN", sgs, "9"), ("SGR_PUSHBACK", sgs, "9"), ("SGR_TOILET", sgs, "9"), ("SGR_WATER", sgs, "9"),
                                          ("SGR_WHEELCHAIR", sgs, "2"), ("SGR_ASU", sgs, "1"), ("SGR_EBT", sgs, "19")])
        assert apr == {"SGR_TURN": "57766.05", "SGR_PUSHBACK": "4500.00", "SGR_TOILET": "2610.00", "SGR_WATER": "2610.00",
                       "SGR_WHEELCHAIR": "140.00", "SGR_ASU": "500.00", "SGR_EBT": "437.00"}
        assert sum(float(v) for k, v in apr.items() if k != "SGR_TURN" and k != "SGR_EBT") == 10360
        # The annex ended on 31 Dec 2025 and no new one is in: its services are still offered, at the last rates.
        offered = {x["code"] for x in station_services(db, station.id, day)}
        assert {"SGR_TURN", "SGR_PUSHBACK", "RAC_LANDING_A320"} <= offered
        got = amounts(day, [("SGR_TURN", sgs, "1"), ("SGR_RAC_FEE_ARR", sgs, "1"), ("SGR_GACA_DEP", sgs, "150")])
        assert got == {"SGR_TURN": "6418.45", "SGR_RAC_FEE_ARR": "100.00", "SGR_GACA_DEP": "150.00"}
    finally:
        db.rollback()
        for c in made:
            c = db.get(Contract, c.id)
            if c is not None:
                for r in db.execute(select(RateVersion).where(RateVersion.contract_id == c.id)).scalars():
                    db.delete(r)
                db.delete(c)
        db.commit()
