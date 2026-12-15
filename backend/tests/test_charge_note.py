"""Ground handling charge note: flight details on each record, the NAC Kathmandu note's services,
and services listed for the whole contract period."""
from sqlalchemy import delete, select

from app.agreements import nac_ktm, qas_doh
from app.models import Contract, FlightLog, FlightService, RateVersion


def _unload(db, reference):
    """Take a loaded agreement out again so the next test (or the next run) can load it."""
    contract = db.execute(select(Contract).where(Contract.reference == reference)).scalar_one_or_none()
    if contract is None:
        return
    logs = select(FlightLog.id).where(FlightLog.station_id == contract.station_id)
    db.execute(delete(FlightService).where(FlightService.flight_log_id.in_(logs)))
    db.execute(delete(FlightLog).where(FlightLog.station_id == contract.station_id))
    db.execute(delete(RateVersion).where(RateVersion.contract_id == contract.id))
    db.delete(contract)
    db.commit()


def _day(client, station, day):
    r = client.get("/api/flight-logs", params={"station_id": str(station.id), "date_from": str(day), "date_to": str(day)})
    assert r.status_code == 200, r.text
    return r.json()


def test_charge_note_details_are_saved_validated_and_exported(world):
    row = world.row("H9701", movement="ARR", flight_type="charter", mtow_kg="77,000", route_from="can",
                    cargo_in_kg="11,275", cargo_out_kg="3195", one_leg_load="yes", atb="no load")
    saved = world.log_flights([row], submit=False)[0]
    assert (saved["flight_type"], saved["mtow_kg"], saved["route_from"], saved["route_to"], saved["movement"]) == (
        "CHARTER", "77000", "CAN", world.station.code, "ARR")
    assert (saved["cargo_in_kg"], saved["cargo_out_kg"], saved["one_leg_load"], saved["atb"]) == ("11275", "3195", True, "NO_LOAD")
    vip = world.log_flights([world.row("H9704", flight_type="VVIP")], submit=False)[0]
    assert vip["flight_type"] == "VIP"
    # Defaults when not given
    plain = world.log_flights([world.row("H9702")], submit=False)[0]
    assert (plain["flight_type"], plain["mtow_kg"], plain["one_leg_load"], plain["atb"]) == ("SCHEDULE", "", False, "")
    # Bad values are refused with the field named, and nothing is saved
    c = world.client(world.agent)
    bad = world.row("H9703", flight_type="cruise", mtow_kg="heavy", route_to="12", cargo_in_kg="-5", atb="maybe")
    r = world.save([bad])
    assert r.status_code == 422
    fields = {e["field"] for e in r.json()["row_errors"]}
    assert {"flight_type", "mtow_kg", "route_to", "cargo_in_kg", "atb"} <= fields
    # Export carries the details
    r = c.get("/api/flight-logs/export", params={"station_id": str(world.station.id), "date_from": str(world.today), "date_to": str(world.today)})
    assert r.status_code == 200
    from io import BytesIO
    from openpyxl import load_workbook
    ws = load_workbook(BytesIO(r.content)).active
    header = [c.value for c in ws[1]]
    rows = [dict(zip(header, [c.value for c in line])) for line in ws.iter_rows(min_row=2)]
    h9701 = next(x for x in rows if x["Flight"] == "H9701")
    # The last row totals the period: passengers, cargo and each service, and the amount.
    total = rows[-1]
    assert total["Station"] == f"Total, {len(rows) - 1} flight(s)" and total["Flight"] is None
    assert total["Cargo in (kg)"] == sum(x["Cargo in (kg)"] or 0 for x in rows[:-1]) >= 11275
    assert (h9701["Type of flt"], h9701["Departure from"], h9701["Cargo in (kg)"], h9701["ATB"]) == (
        "Charter", "CAN", 11275, "No load change")
    # As on screen: no MTOW, and passengers by nationality only at Kathmandu and Dhaka.
    assert "MTOW (kg)" not in header and not {"Nepali", "Foreigner", "Transit (DT)", "Infant"} & set(header)
    assert "Total POB" in header
    # One invoice only: just that invoice's services and amount (this station's contracts are neither kind).
    period = {"station_id": str(world.station.id), "date_from": str(world.today), "date_to": str(world.today)}
    assert len(header) > 25
    one = c.get("/api/flight-logs/export", params={**period, "kind": "AIRPORT"})
    assert one.status_code == 200 and "airport" in one.headers["content-disposition"]
    assert len([x.value for x in load_workbook(BytesIO(one.content)).active[1]]) >= 25
    assert c.get("/api/flight-logs/export", params={**period, "kind": "OTHER"}).status_code == 422


def test_nac_charge_note_services_load_for_kathmandu(world, db):
    assert len(nac_ktm.SERVICES) == 12 and len({s[0] for s in nac_ktm.SERVICES}) == 12
    _unload(db, nac_ktm.CONTRACT_REF)
    station = world.new_station("Asia/Kathmandu")
    contract, drafts, unclear = nac_ktm.load(db, station, world.admin)
    db.commit()
    assert contract.valid_to is None and contract.currency == "USD" and not unclear
    assert {r.status for r in drafts} == {"DRAFT"}
    manager = world.user("STATION_MANAGER", stations=[station])
    db.commit()
    mc = world.client(manager)
    services = {s["code"]: s for s in _day(mc, station, world.today)["services"]}
    assert set(services) == {s[0] for s in nac_ktm.SERVICES}
    assert services["NAC_HIGH_LOADER"]["unit"] == "per hour" and services["NAC_GH_MTOW"]["sgha_section"] == "Line A" and services["NAC_GH_MTOW"]["category"] == "KTM station"
    # A flight recorded the way charge note 3530 was filled in, then verified by the sector manager
    row = world.row("H9701", movement="ARR", aircraft_reg="9N-ALW", flight_type="CHARTER",
                    mtow_kg="77000", route_from="CAN", pax_adult="0", pax_child="0", pax_infant="0",
                    services={"NAC_GH_MTOW": "1", "NAC_CARGO_IN": "11275", "NAC_CARGO_OUT": "3195", "NAC_PEAK_CHARTER": "1",
                              "NAC_POTABLE_WATER": "1", "NAC_HIGH_LOADER": "1", "NAC_BELT_LOADER": "1", "NAC_MANPOWER": "12"})
    r = world.save([row], station=station, user=manager)
    assert r.status_code == 200, r.text
    rec = r.json()["rows"][0]
    assert rec["services"]["NAC_CARGO_IN"] == "11275" and rec["services"]["NAC_MANPOWER"] == "12"
    r = mc.post("/api/flight-logs/verify", json={"ids": [rec["id"]], "verified_by_name": "Sita Tamang"})
    assert r.status_code == 200 and r.json()["rows"][0]["status"] == "VERIFIED"
    # The admin page offers both agreements, NAC with no end date
    agreements = {a["key"]: a for a in world.client(world.admin).get("/api/admin/agreements").json()}
    assert agreements["ktm-station"]["valid_to"] is None and agreements["ktm-station"]["services"] == 12
    assert agreements["ktm-station"]["title"] == "KTM station" and agreements["ktm-station"]["reference"] == "KTM-STATION"
    assert agreements["ktm-station"]["loaded_at_station"] == station.code and agreements["qas-doh"]["services"] == 69
    _unload(db, nac_ktm.CONTRACT_REF)


def test_doha_services_stay_listed_for_the_whole_contract_after_rates_expire(world, db):
    _unload(db, qas_doh.CONTRACT_REF)
    station = world.new_station("Asia/Qatar")
    qas_doh.load(db, station, world.admin)
    db.commit()
    try:
        # Most QAS rates end on 31 March 2025, but the contract runs to 31 March 2027.
        services = _day(world.client(world.admin), station, world.today)["services"]
        assert len(services) == 69
    finally:
        _unload(db, qas_doh.CONTRACT_REF)


def test_nac_appendix_1_loads_and_merges_with_the_ktm_station_list(world, db):
    from decimal import Decimal
    from app.agreements import nac_sgha
    codes = [s[0] for s in nac_sgha.SERVICES]
    assert len(codes) == len(set(codes)) == 115
    # Every priced line is a positive or free rate; lines without a figure are on quotation
    assert all(s[5] is None or Decimal(s[5]) >= 0 for s in nac_sgha.SERVICES)
    assert {s[0] for s in nac_sgha.SERVICES if s[5] is None} == {
        "NAC_GPU_28V", "NAC_OFFLOAD_CARGO_REMAKE", "NAC_OFFLOAD_CARGO", "NAC_T_CAL_VOLT", "NAC_T_CAL_AMP",
        "NAC_T_CAL_MULTI", "NAC_T_CAL_TORQUE"}

    # A station without an NAC contract gets its own contract NAC-SGHA-<code>
    pkr = world.new_station("Asia/Kathmandu")
    contract, clear, unclear = nac_sgha.load(db, pkr, world.admin)
    db.commit()
    assert contract.reference == f"NAC-SGHA-{pkr.code}" and contract.tax_pct == 13
    assert len(clear) + len(unclear) == 115 and len(unclear) == 2
    gpu = next(r for r in clear if r.service_code == "NAC_GPU_140")
    assert (gpu.unit_rate, gpu.round_up, gpu.status) == (Decimal("180"), True, "DRAFT")
    # The main charge first, then cargo, then the services on NAC's invoice; the adjustments come with it
    from app.models import RateAdjustment, ServiceType
    order = sorted(codes, key=lambda c: db.get(ServiceType, c).sort_order)
    assert order[:1] == nac_sgha.BASIC_ORDER and order[1:6] == nac_sgha.CARGO_ORDER
    assert order[6:22] == nac_sgha.MOST_USED_ORDER and db.get(ServiceType, "NAC_SF_BOOTH").preselected
    assert db.get(ServiceType, "NAC_BASIC_HANDLING").adjustable
    assert next(r for r in clear if r.service_code == "NAC_BASIC_HANDLING").unit_rate == Decimal("2200")
    adj = {a.code: (a.percent, a.active) for a in db.execute(select(RateAdjustment).where(
        RateAdjustment.contract_id == contract.id)).scalars()}
    assert adj["INTL_NEPALI_REG"] == (Decimal("-10"), True) and adj["PROMO_GBIA_PKR"] == (Decimal("-50"), True)
    assert len(adj) == 7
    try:
        nac_sgha.load(db, pkr, world.admin)
        raise AssertionError("loaded twice")
    except ValueError:
        db.rollback()

    # The KTM station list (charge note) is the same vendor: Appendix 1 is added to that contract,
    # and its four overlapping drafts take the Appendix 1 rates.
    _unload(db, nac_ktm.CONTRACT_REF)
    ktm = world.new_station("Asia/Kathmandu")
    ktm_contract, _, _ = nac_ktm.load(db, ktm, world.admin)
    db.commit()
    merged, clear2, unclear2 = nac_sgha.load(db, ktm, world.admin)
    db.commit()
    assert merged.id == ktm_contract.id
    rates = {r.service_code: r for r in db.execute(select(RateVersion).where(RateVersion.contract_id == merged.id)).scalars()}
    assert len(rates) == 12 + 115 - 4
    assert (rates["NAC_HIGH_LOADER"].unit_rate, rates["NAC_POTABLE_WATER"].unit_rate) == (Decimal("300"), Decimal("90"))
    assert rates["NAC_GH_MTOW"].unit_rate == Decimal("2266")              # charge-note only lines stay
    agreements = {a["key"]: a for a in world.client(world.admin).get("/api/admin/agreements").json()}
    assert agreements["nac-sgha"]["multi_station"] and set(agreements["nac-sgha"]["loaded_at_stations"]) == {pkr.code, ktm.code}
    _unload(db, nac_ktm.CONTRACT_REF)
    _unload(db, f"NAC-SGHA-{pkr.code}")
