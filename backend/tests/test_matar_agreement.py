"""Doha has two invoices: MATAR's airport invoice and QAS's ground handling invoice. Both load as drafts and
one flight is priced against both, each in its own group."""
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.agreements import matar_doh, qas_doh
from app.models import Contract, FlightLog, FlightService, RateVersion, ServiceType
from app.services.costing import RateBook, cost_flight


def test_schedule_is_internally_consistent():
    codes = [s[0] for s in matar_doh.SERVICES]
    assert len(codes) == len(set(codes)) == 20 and all(c.startswith("MATAR_") and len(c) <= 24 for c in codes)
    assert set(matar_doh.PRESELECTED) <= set(codes) and len(matar_doh.PRESELECTED) == 10
    assert matar_doh.PRESELECTED[:7] == ["MATAR_LANDING_A319", "MATAR_LANDING_A320", "MATAR_PARKING", "MATAR_PLB_NB", "MATAR_GPU_NB",
                                         "MATAR_ACU_NB", "MATAR_FEGP_NB"]
    # 150 + 13 per 1,000 kg or part: A319 (70,000 kg) 1,060 and A320 (77,000 kg) 1,151.
    assert [matar_doh.landing_charge(w) for w in (70000, 77000, 76200, 7000, 140000)] == [1060, 1151, 1151, 85, 2260]
    assert matar_doh.summary()["rates"] == 20


def test_one_doha_flight_is_priced_on_both_invoices(world, db):
    station = world.new_station("Asia/Qatar")
    made = []
    try:
        for mod in (matar_doh, qas_doh):
            contract, clear, unclear = mod.load(db, station, world.admin)
            made.append(contract)
        db.flush()
        assert [c.invoice_kind for c in made] == ["AIRPORT", "GROUND_HANDLING"]
        # The invoices' lines are already on a new flight, MATAR's after QAS's, each in its invoice's order.
        pre = sorted((s for s in db.execute(select(ServiceType).where(ServiceType.preselected.is_(True))).scalars()
                      if s.code.startswith("MATAR_")), key=lambda s: s.sort_order)
        assert [s.code for s in pre] == matar_doh.PRESELECTED

        day = date(2026, 11, 3)
        matar, qas = made[0].vendor_id, made[1].vendor_id

        def flight(mtow, reg, services):
            log = FlightLog(station_id=station.id, operating_date=day, flight_number="H9565", movement="ARR", aircraft_reg=reg,
                            aircraft_type="A320", mtow_kg=mtow, flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False)
            log.services = [FlightService(service_code=c, vendor_id=v, quantity=Decimal(q), not_used=False, note="") for c, v, q in services]
            return log

        services = [("MATAR_LANDING_A320", matar, "1"), ("MATAR_PARKING", matar, "1"),
                    ("MATAR_PLB_NB", matar, "1"), ("MATAR_GPU_NB", matar, "1"), ("MATAR_ADF_DEP", matar, "152"),
                    ("MATAR_PFC_DEP", matar, "152"), ("MATAR_PSSF_DEP", matar, "152"),
                    ("TURN_A320", qas, "1"), ("DCS", qas, "152"), ("PRM_WCHR", qas, "2")]
        book = RateBook(db, station.id, day, day, include_drafts=True)
        # MTOW typed on the flight: 77,000 kg, as on MATAR's invoice (150 + 13 x 77 = 1,151 a landing).
        cost = cost_flight(book, flight(77000, "", services))
        assert cost["complete"], cost["problems"]
        by = {g["contract"]: g for g in cost["by_contract"]}
        assert set(by) == {matar_doh.CONTRACT_REF, qas_doh.CONTRACT_REF} and {g["currency"] for g in by.values()} == {"QAR"}
        m = {line["service_code"]: line["amount"] for line in by[matar_doh.CONTRACT_REF]["lines"]}
        assert m == {"MATAR_ADF_DEP": "9120.00", "MATAR_PFC_DEP": "9120.00", "MATAR_PSSF_DEP": "1520.00", "MATAR_LANDING_A320": "1151.00",
                     "MATAR_PLB_NB": "530.00", "MATAR_GPU_NB": "610.00", "MATAR_PARKING": "115.10"}
        assert by[matar_doh.CONTRACT_REF]["tax"] == "0.00"
        q = {line["service_code"]: line["amount"] for line in by[qas_doh.CONTRACT_REF]["lines"]}
        assert q == {"TURN_A320": "13868.00", "DCS": "820.80", "PRM_WCHR": "206.00"}
        # The landing rate no longer depends on a typed MTOW.
        assert cost_flight(book, flight(None, "", services))["by_contract"][0]["lines"] == cost["by_contract"][0]["lines"]
        # The A319 lands at its own rate, and parking is 10% of it.
        a319 = cost_flight(book, flight(None, "", [("MATAR_LANDING_A319", matar, "1"), ("MATAR_PARKING", matar, "1")]))
        assert {l["service_code"]: l["amount"] for l in a319["by_contract"][0]["lines"]} == {"MATAR_LANDING_A319": "1060.00", "MATAR_PARKING": "106.00"}
        # Parking without a landing charge on the flight has nothing to take 10% of.
        alone = cost_flight(book, flight(None, "", [("MATAR_PARKING", matar, "1")]))
        assert not alone["by_contract"] or alone["by_contract"][0]["subtotal"] == "0.00"
    finally:
        db.rollback()
        for c in made:
            c = db.get(Contract, c.id)
            if c is not None:
                for r in db.execute(select(RateVersion).where(RateVersion.contract_id == c.id)).scalars():
                    db.delete(r)
                db.delete(c)
        db.commit()
