"""Kuala Lumpur has two invoices: KLIA's airport invoice and Pos Aviation's ground handling invoice."""
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.agreements import klia_kul, pos_kul
from app.models import Contract, FlightLog, FlightService, RateVersion, ServiceType
from app.services.costing import RateBook, cost_flight


def test_tables_are_internally_consistent():
    for mod, n in ((klia_kul, 15), (pos_kul, 81)):
        codes = [s[0] for s in mod.SERVICES]
        assert len(codes) == len(set(codes)) == n and all(len(c) <= 24 for c in codes)
        assert set(mod.PRESELECTED) <= set(codes)
        assert all(len(s[1]) <= 30 and len(s[2]) <= 120 and len(s[3]) <= 60 and len(s[4]) <= 40 for s in mod.SERVICES), \
            [s[0] for s in mod.SERVICES if len(s[1]) > 30 or len(s[2]) > 120 or len(s[3]) > 60 or len(s[4]) > 40]
    # The landing rates on the station's KLIA invoice: A320 (77,000 kg) and A319 (70,000 kg) in 2026.
    assert klia_kul.landing_charge(77000, date(2026, 11, 8)) == Decimal("946.61")
    assert klia_kul.landing_charge(70000, date(2026, 11, 8)) == Decimal("850.99")
    assert klia_kul.landing_charge(77000, date(2025, 5, 1)) == Decimal("497.55") + Decimal("6.67") * 64
    assert klia_kul.landing_charge(4200, date(2026, 5, 1)) == Decimal("4.37") * 9


def test_one_kuala_lumpur_flight_is_priced_on_both_invoices(world, db):
    station = world.new_station("Asia/Kuala_Lumpur")
    made = []
    try:
        for mod in (klia_kul, pos_kul):
            made.append(mod.load(db, station, world.admin)[0])
        db.flush()
        assert [c.invoice_kind for c in made] == ["AIRPORT", "GROUND_HANDLING"]
        pre = sorted((s for s in db.execute(select(ServiceType).where(ServiceType.preselected.is_(True))).scalars()
                      if s.code.startswith("KLIA_")), key=lambda s: s.sort_order)
        assert [s.code for s in pre] == klia_kul.PRESELECTED
        pos_pre = sorted((s for s in db.execute(select(ServiceType).where(ServiceType.preselected.is_(True))).scalars()
                          if s.code.startswith("POS_")), key=lambda s: s.sort_order)
        assert [s.code for s in pos_pre] == pos_kul.PRESELECTED
        day = date(2026, 11, 10)
        klia, pos = made[0].vendor_id, made[1].vendor_id

        def flight(mtow, services):
            log = FlightLog(station_id=station.id, operating_date=day, flight_number="H9781", movement="ARR", aircraft_reg="",
                            aircraft_type="A320", mtow_kg=mtow, flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False)
            log.services = [FlightService(service_code=c, vendor_id=v, quantity=Decimal(q), not_used=False, note="") for c, v, q in services]
            return log

        services = [("KLIA_LANDING_A320", klia, "1"), ("KLIA_PBB", klia, "1"), ("KLIA_CIC", klia, "1"), ("KLIA_PSC", klia, "151"),
                    ("KLIA_PSC_ADDL", klia, "151"), ("KLIA_PSSC", klia, "151"), ("KLIA_FASS_GUARD", klia, "9"),
                    ("POS_TURN", pos, "1"), ("POS_CARGO", pos, "1500"), ("POS_OFFSCHED_2_4H", pos, "1"), ("POS_GPU", pos, "0.5"),
                    ("POS_STAIRS_NB", pos, "1.5"), ("POS_TRUCK_HANDLING", pos, "400")]
        book = RateBook(db, station.id, day, day, include_drafts=True)
        cost = cost_flight(book, flight(77000, services))
        assert cost["complete"], cost["problems"]
        by = {g["contract"]: g for g in cost["by_contract"]}
        k = {line["service_code"]: line["amount"] for line in by[klia_kul.CONTRACT_REF]["lines"]}
        # Half of the station's invoice for 8 to 14 Nov 2026 (2 flights, 302 passengers, 18 guard units).
        assert k == {"KLIA_LANDING_A320": "946.61", "KLIA_PBB": "161.00", "KLIA_CIC": "79.10", "KLIA_PSC": "9362.00",
                     "KLIA_PSC_ADDL": "755.00", "KLIA_PSSC": "906.00", "KLIA_FASS_GUARD": "431.91"}
        p = {line["service_code"]: line["amount"] for line in by[pos_kul.CONTRACT_REF]["lines"]}
        assert p == {"POS_TURN": "2350.00", "POS_CARGO": "180.00", "POS_OFFSCHED_2_4H": "352.50", "POS_GPU": "430.00",
                     "POS_STAIRS_NB": "400.00", "POS_TRUCK_HANDLING": "150.00"}
        # The A319 landing line is the invoice's second rate, whatever MTOW the flight recorded.
        a319 = cost_flight(book, flight(None, [("KLIA_LANDING_A319", klia, "1")]))
        assert a319["by_contract"][0]["lines"][0]["amount"] == "850.99"
        a320 = cost_flight(book, flight(None, [("KLIA_LANDING_A320", klia, "1")]))
        assert a320["by_contract"][0]["lines"][0]["amount"] == "946.61"
        # Nothing is published for landing after 31 December 2026: the 2026 rate is used until the new one is entered.
        late = RateBook(db, station.id, date(2027, 1, 5), date(2027, 1, 5), include_drafts=True)
        log = flight(77000, [("KLIA_LANDING_A320", klia, "1")])
        log.operating_date = date(2027, 1, 5)
        line = cost_flight(late, log)["by_contract"][0]["lines"][0]
        assert (line["amount"], line["carried_from"]) == ("946.61", "2026-12-31")
    finally:
        db.rollback()
        for c in made:
            c = db.get(Contract, c.id)
            if c is not None:
                for r in db.execute(select(RateVersion).where(RateVersion.contract_id == c.id)).scalars():
                    db.delete(r)
                db.delete(c)
        db.commit()
