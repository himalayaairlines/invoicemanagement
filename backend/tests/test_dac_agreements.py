"""Dhaka: Biman Bangladesh's ground handling invoice, checked against Annex B1.1."""
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.agreements import biman_dac, caab_dac_bdt, caab_dac_usd
from app.models import Contract, FlightLog, FlightService, RateVersion, ServiceType
from app.services.costing import RateBook, cost_flight


def test_table_is_internally_consistent():
    codes = [s[0] for s in biman_dac.SERVICES]
    assert len(codes) == len(set(codes)) and all(len(c) <= 24 for c in codes)
    assert set(biman_dac.PRESELECTED) <= set(codes)
    assert all(len(s[1]) <= 30 and len(s[2]) <= 120 and len(s[3]) <= 60 and len(s[4]) <= 40 for s in biman_dac.SERVICES)


def test_october_2026_invoice_line(world, db):
    station = world.new_station("Asia/Dhaka")
    contract = None
    try:
        contract = biman_dac.load(db, station, world.admin)[0]
        db.flush()
        pre = sorted((s for s in db.execute(select(ServiceType).where(ServiceType.preselected.is_(True))).scalars()
                      if s.code.startswith("BG_")), key=lambda s: s.sort_order)
        assert [s.code for s in pre] == biman_dac.PRESELECTED
        v = contract.vendor_id

        def amounts(day, services):
            log = FlightLog(station_id=station.id, operating_date=day, flight_number="H9679", movement="DEP", aircraft_reg="",
                            aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False)
            log.services = [FlightService(service_code=c, vendor_id=v, quantity=Decimal(q), not_used=False, note="") for c, q in services]
            cost = cost_flight(RateBook(db, station.id, day, day, include_drafts=True), log)
            assert cost["complete"], cost["problems"]
            return {line["service_code"]: line["amount"] for g in cost["by_contract"] for line in g["lines"]}

        # Line 3 of the October 2026 invoice: 123 passengers, 123 tags; basic, DCS, pax step, ramp coach, B/PASS, B/TAG.
        got = amounts(date(2026, 10, 5), [("BG_TURN", "1"), ("BG_DCS", "123"), ("BG_PAX_STEP", "1"), ("BG_RAMP_COACH", "1"),
                                          ("BG_BOARDING_PASS", "184"), ("BG_BAG_TAG", "123"), ("BG_HEADSET", "1"), ("CARGO_BG", "1000"),
                                          ("BG_TECH_LANDING", "1")])
        assert got == {"BG_TURN": "2200.00", "BG_DCS": "98.40", "BG_PAX_STEP": "90.00", "BG_RAMP_COACH": "150.00",
                       "BG_BOARDING_PASS": "9.20", "BG_BAG_TAG": "7.38", "BG_HEADSET": "46.00", "CARGO_BG": "70.00",
                       "BG_TECH_LANDING": "1100.00"}
    finally:
        db.rollback()
        c = db.get(Contract, contract.id) if contract is not None else None
        if c is not None:
            for r in db.execute(select(RateVersion).where(RateVersion.contract_id == c.id)).scalars():
                db.delete(r)
            db.delete(c)
        db.commit()


def test_caab_taxes_per_departing_passenger(world, db):
    station = world.new_station("Asia/Dhaka")
    made = []
    try:
        for mod in (caab_dac_bdt, caab_dac_usd):
            made.append(mod.load(db, station, world.admin)[0])
        db.flush()
        assert [(c.invoice_kind, c.currency) for c in made] == [("AIRPORT", "BDT"), ("AIRPORT", "USD")]
        bdt, usd = made[0].vendor_id, made[1].vendor_id
        log = FlightLog(station_id=station.id, operating_date=date(2026, 10, 2), flight_number="H9679", movement="DEP", aircraft_reg="",
                        aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False)
        codes = [(c, bdt) for c in caab_dac_bdt.PRESELECTED] + [(c, usd) for c in caab_dac_usd.PRESELECTED]
        log.services = [FlightService(service_code=c, vendor_id=v, quantity=Decimal(100), not_used=False, note="") for c, v in codes]
        cost = cost_flight(RateBook(db, station.id, log.operating_date, log.operating_date, include_drafts=True), log)
        assert cost["complete"], cost["problems"]
        got = {line["service_code"]: line["amount"] for g in cost["by_contract"] for line in g["lines"]}
        assert got == {"CAAB_OW": "100000.00", "CAAB_OW_ASIA": "250000.00", "CAAB_FATT": "200000.00", "CAAB_FATT_AREA2": "400000.00",
                       "CAAB_BD": "50000.00", "CAAB_E5_BD": "7500.00",
                       "CAAB_P7": "500.00", "CAAB_P8": "600.00", "CAAB_E5_P7": "75.00", "CAAB_E5_P8": "90.00"}
    finally:
        db.rollback()
        for c in made:
            c = db.get(Contract, c.id)
            if c is not None:
                for r in db.execute(select(RateVersion).where(RateVersion.contract_id == c.id)).scalars():
                    db.delete(r)
                db.delete(c)
        db.commit()


def test_corrected_caab_sheet_replaces_the_first_rates(world, db):
    """The first sheet held OW 3,000 and FATT 6,000; the corrected one: OW to SAARC 500 up to 17 Jan 2025 and 1,000 from
    18 Jan 2025, FATT area 3 2,000. A system loaded from the first sheet is corrected on start, once."""
    station = world.new_station("Asia/Dhaka")
    contract = None
    try:
        contract = caab_dac_bdt.load(db, station, world.admin)[0]
        db.flush()
        for code, wrong in (("CAAB_OW", "3000"), ("CAAB_FATT", "6000")):
            for r in db.execute(select(RateVersion).where(RateVersion.contract_id == contract.id, RateVersion.service_code == code)).scalars():
                db.delete(r)
            db.add(RateVersion(contract_id=contract.id, service_code=code, unit_rate=Decimal(wrong), effective_from=date(2020, 8, 16),
                               status="DRAFT", created_by=world.admin.id))
        db.flush()
        done = caab_dac_bdt.upgrade(db, contract, world.admin)
        assert done and "2 rate(s) corrected" in done[0]
        assert caab_dac_bdt.upgrade(db, contract, world.admin) == []

        def amount(day, code):
            log = FlightLog(station_id=station.id, operating_date=day, flight_number="H9679", movement="DEP", aircraft_reg="",
                            aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False)
            log.services = [FlightService(service_code=code, vendor_id=contract.vendor_id, quantity=Decimal(1), not_used=False, note="")]
            cost = cost_flight(RateBook(db, station.id, day, day, include_drafts=True), log)
            assert cost["complete"], cost["problems"]
            return cost["by_contract"][0]["lines"][0]["amount"]

        assert amount(date(2025, 1, 17), "CAAB_OW") == "500.00"
        assert amount(date(2025, 1, 18), "CAAB_OW") == "1000.00"
        assert amount(date(2026, 12, 1), "CAAB_FATT") == "2000.00"
        assert amount(date(2026, 12, 1), "CAAB_FATT_AREA1") == "6000.00"
    finally:
        db.rollback()
        c = db.get(Contract, contract.id) if contract is not None else None
        if c is not None:
            for r in db.execute(select(RateVersion).where(RateVersion.contract_id == c.id)).scalars():
                db.delete(r)
            db.delete(c)
        db.commit()
