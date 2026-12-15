"""Rate sheet fixed by the contract team, and the actual cost of each flight as per contract."""
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook

from app.models import ServiceType


def _service(world, code, name):
    if world.db.get(ServiceType, code) is None:
        world.db.add(ServiceType(code=code, name=name, unit="per flight", sort_order=50))
        world.db.commit()


def _rate(client, world, code, **over):
    body = {"contract_id": str(world.contract.id), "service_code": code, "unit_rate": "0", "effective_from": "2020-01-01", **over}
    r = client.post("/api/admin/rate-versions", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_contract_team_fixes_rates_with_a_second_person_approving(world):
    team1, team2 = world.user("CONTRACT_TEAM"), world.user("CONTRACT_TEAM")
    world.db.commit()
    c1, c2 = world.client(team1), world.client(team2)
    me = c1.get("/api/auth/me").json()
    assert {"rates.manage", "rates.view", "costs.view"} <= set(me["capabilities"]) and "admin" not in me["capabilities"]
    assert str(world.station.id) in {s["id"] for s in me["stations"]}           # every station
    _service(world, "PEAKX", "Peak hour surcharge")
    rid = _rate(c1, world, "PEAKX", basis="PERCENT", percent="25", percent_of=["HANDLING"])
    assert c1.post(f"/api/admin/rate-versions/{rid}/approve").status_code == 403   # not by the person who entered it
    assert c2.post(f"/api/admin/rate-versions/{rid}/approve").status_code == 200
    # Rules: a percentage needs a percent and no MTOW band; MTOW band must be in order
    bad = {"contract_id": str(world.contract.id), "service_code": "PEAKX", "unit_rate": "0", "effective_from": "2031-01-01"}
    assert c1.post("/api/admin/rate-versions", json={**bad, "basis": "PERCENT"}).status_code == 422
    assert c1.post("/api/admin/rate-versions", json={**bad, "basis": "PERCENT", "percent": "5", "mtow_to_kg": 5}).status_code == 422
    assert c1.post("/api/admin/rate-versions", json={**bad, "unit_rate": "5", "mtow_from_kg": 9000, "mtow_to_kg": 10}).status_code == 422
    # Tax on the contract
    assert c1.patch(f"/api/admin/contracts/{world.contract.id}", json={"tax_pct": "13"}).status_code == 200
    # Station staff cannot see or change rates; the sector manager can see them but not change them
    assert world.client(world.agent).get("/api/ratesheet", params={"station_id": str(world.station.id)}).status_code == 403
    mc = world.client(world.manager)
    sheet = mc.get("/api/ratesheet", params={"station_id": str(world.station.id)}).json()
    contract = next(c for c in sheet["contracts"] if c["reference"] == world.contract.reference)
    peak = next(s for s in contract["services"] if s["code"] == "PEAKX")
    assert peak["in_force"][0]["basis"] == "PERCENT" and peak["in_force"][0]["percent"] == "25"
    assert contract["tax_pct"] == "13"
    assert mc.post("/api/admin/rate-versions", json={**bad, "unit_rate": "1"}).status_code == 403
    # The admin screens stay closed to the contract team
    assert c1.get("/api/admin/users").status_code == 403


def test_flight_cost_as_per_contract(world):
    team1, team2 = world.user("CONTRACT_TEAM"), world.user("CONTRACT_TEAM")
    world.db.commit()
    c1, c2 = world.client(team1), world.client(team2)
    _service(world, "PEAKY", "Peak hour flight")
    _service(world, "BASICM", "Handling by MTOW")
    ids = [_rate(c1, world, "PEAKY", basis="PERCENT", percent="25", percent_of=["HANDLING"]),
           _rate(c1, world, "BASICM", unit_rate="500", mtow_from_kg=0, mtow_to_kg=50000),
           _rate(c1, world, "BASICM", unit_rate="900", mtow_from_kg=50001, mtow_to_kg=100000)]
    r = c2.post(f"/api/admin/contracts/{world.contract.id}/approve-drafts")
    assert r.json()["approved"] == 3, r.text
    c1.patch(f"/api/admin/contracts/{world.contract.id}", json={"tax_pct": "13"})

    # HANDLING 1 x 1000, PAXSVC 155 x 2.5, GPU 1.5 x 80, BASICM by MTOW 77,000 kg -> 900, PEAKY 25% of handling
    row = world.row("H9501", mtow_kg="77000", services={"HANDLING": "1", "PAXSVC": "155", "GPU": "1.5", "BASICM": "1", "PEAKY": "1"})
    rec = world.log_flights([row])[0]
    assert rec["status"] == "VERIFIED"
    cost = world.client(world.manager).get(f"/api/flight-logs/{rec['id']}/cost").json()
    assert cost["complete"] and not cost["problems"]
    g = cost["by_contract"][0]
    amounts = {line["service_code"]: line["amount"] for line in g["lines"]}
    assert amounts == {"HANDLING": "1000.00", "PAXSVC": "387.50", "GPU": "120.00", "BASICM": "900.00", "PEAKY": "250.00"}
    assert (g["subtotal"], g["tax"], g["total"]) == ("2657.50", "345.48", "3002.98")

    # Without an MTOW (none typed, none held for the aircraft) the weight-banded rate cannot be chosen: reported, left out of the total
    from app.models import Aircraft
    world.db.get(Aircraft, "9N-AJK").mtow_kg = None
    world.db.commit()
    rec2 = world.log_flights([world.row("H9502", aircraft_reg="9N-AJK", aircraft_type="A319", services={"HANDLING": "1", "BASICM": "1"})])[0]
    cost2 = world.client(world.manager).get(f"/api/flight-logs/{rec2['id']}/cost").json()
    assert not cost2["complete"] and "MTOW" in cost2["problems"][0]["problem"]
    assert cost2["by_contract"][0]["subtotal"] == "1000.00"

    # Station staff see the cost of their station's flights, not other stations'
    assert world.client(world.agent).get(f"/api/flight-logs/{rec['id']}/cost").status_code == 200
    assert world.client(world.other_agent).get(f"/api/flight-logs/{rec['id']}/cost").status_code == 404

    # Report and export for the period, totals per currency
    params = {"station_id": str(world.station.id), "date_from": str(world.today), "date_to": str(world.today)}
    rep = c1.get("/api/costs", params=params).json()
    assert rep["flights_with_problems"] == 1
    assert Decimal(rep["totals"][0]["total"]) == Decimal("3002.98") + Decimal("1130.00")
    xl = c1.get("/api/costs/export", params=params)
    assert xl.status_code == 200
    wb = load_workbook(BytesIO(xl.content))
    assert {"Cost lines", "Flights"} <= set(wb.sheetnames)
    assert any(r[7] == "Peak hour flight" and r[13] == 250 for r in wb["Cost lines"].iter_rows(min_row=2, values_only=True))
    assert c1.get("/api/costs", params={**params, "date_from": "2020-01-01"}).status_code == 422   # period too long
    world.db.get(Aircraft, "9N-AJK").mtow_kg = 70000
    world.db.commit()


def test_passengers_by_nationality_and_cargo_drive_psc_and_tsf(world):
    # POB: Nepali, foreigner, transit (DT) are whole numbers; cargo weight in kg
    bad = world.row("H9601", pax_adult="150", pax_child="12", pax_infant="1", pax_nepali="100", pax_foreign="6o",
                    pax_transit="-2", cargo_in_kg="12.34")
    r = world.save([bad])
    assert r.status_code == 422
    errs = {e["field"]: e["message"] for e in r.json()["row_errors"]}
    assert {"pax_foreign", "pax_transit", "cargo_in_kg"} <= set(errs)

    team1, team2 = world.user("CONTRACT_TEAM"), world.user("CONTRACT_TEAM")
    world.db.commit()
    t1, t2 = world.client(team1), world.client(team2)
    _service(world, "PSC_X", "Passenger service charge")
    _service(world, "TSF_X", "Tourism service fee")
    _service(world, "CARGO_X", "Cargo handling")
    _rate(t1, world, "PSC_X", unit_rate="700", quantity_from="POB_TOTAL")
    _rate(t1, world, "TSF_X", unit_rate="1130", quantity_from="POB_FOREIGN")
    _rate(t1, world, "CARGO_X", unit_rate="0.06", quantity_from="CARGO_KG")
    assert t1.post("/api/admin/rate-versions", json={"contract_id": str(world.contract.id), "service_code": "PSC_X",
                   "unit_rate": "1", "effective_from": "2030-01-01", "quantity_from": "CREW"}).status_code == 422
    t2.post(f"/api/admin/contracts/{world.contract.id}/approve-drafts")

    services = {"PSC_X": "1", "TSF_X": "1", "CARGO_X": "1"}
    good = world.row("H9602", movement="DEP", pax_adult="150", pax_child="12", pax_infant="1", pax_nepali="103",
                     pax_foreign="60", cargo_in_kg="11275", cargo_out_kg="3195", services=services)
    rec = world.log_flights([good])[0]
    assert (rec["pax_nepali"], rec["pax_foreign"], rec["cargo_in_kg"], rec["cargo_out_kg"]) == ("103", "60", "11275", "3195")
    cost = world.client(world.manager).get(f"/api/flight-logs/{rec['id']}/cost").json()
    lines = {x["service_code"]: x for x in cost["by_contract"][0]["lines"]}
    assert (lines["PSC_X"]["quantity"], lines["PSC_X"]["amount"]) == ("163", "114100.00")
    assert (lines["TSF_X"]["quantity"], lines["TSF_X"]["amount"]) == ("60", "67800.00")
    assert (lines["CARGO_X"]["quantity"], lines["CARGO_X"]["amount"]) == ("14470", "868.20")   # as on the KTM charge note
    assert "foreign passengers" in lines["TSF_X"]["band"]

    # Without the nationality split the passenger charges cannot be priced, and say why
    rec2 = world.log_flights([world.row("H9603", services={"PSC_X": "1"})])[0]
    cost2 = world.client(world.manager).get(f"/api/flight-logs/{rec2['id']}/cost").json()
    assert "Nepalese and foreign passengers" in cost2["problems"][0]["problem"]


def _approved(world, code, rate):
    from app.models import RateVersion, ServiceType
    from datetime import date, datetime, timezone
    if world.db.get(ServiceType, code) is None:
        world.db.add(ServiceType(code=code, name=code.title(), unit="per turn"))
        world.db.flush()
    world.db.add(RateVersion(contract_id=world.contract.id, service_code=code, unit_rate=Decimal(rate),
                             effective_from=date(2020, 1, 1), status="APPROVED", created_by=world.admin.id,
                             approved_by=world.admin2.id, approved_at=datetime.now(timezone.utc)))
    world.db.commit()


def test_handling_charge_adjustments_are_added_on_the_base_rate(world):
    """Turnaround handling USD 2,200: -10% Nepali-registered international always applies; charter +30%,
    VIP +100%, one-leg load -15% are added on the base; an ATB adds 50% or 100% of the adjusted rate."""
    from app.agreements.nac_sgha import ADJUSTMENTS
    from app.models import RateAdjustment, ServiceType
    code = "TURN_" + world.station.code
    _approved(world, code, "2200")
    world.db.get(ServiceType, code).adjustable = True
    for sort, (acode, label, pct, condition, active) in enumerate(ADJUSTMENTS):
        world.db.add(RateAdjustment(contract_id=world.contract.id, code=acode, label=label, percent=Decimal(pct),
                                    condition=condition, active=active, sort_order=sort))
    world.db.commit()

    def amount(**over):
        rec = world.log_flights([world.row(f"H{9000 + amount.n}", services={code: "1"}, **over)], submit=False)[0]
        amount.n += 1
        cost = world.client(world.agent).get(f"/api/flight-logs/{rec['id']}/cost").json()
        return {x["service_code"]: x for x in cost["by_contract"][0]["lines"]}[code]
    amount.n = 1

    assert amount()["amount"] == "1980.00"                              # 2200 - 10%
    assert amount(flight_type="Charter")["amount"] == "2640.00"          # 2200 - 10% + 30%
    assert amount(flight_type="VIP")["amount"] == "4180.00"              # 2200 - 10% + 100%
    c = world.client(world.agent)
    rec = world.log_flights([world.row("H9097", flight_type="Charter", one_leg_load=True, services={code: "1", "PAXSVC": "150"}),
                             world.row("H9098", services={code: "1"})], submit=False)
    inv = c.post("/api/flight-logs/invoice", json={"station_id": str(world.station.id), "ids": [r["id"] for r in rec]}).json()["invoice"]
    doc = inv["invoices"][0]
    basic = {l["label"]: l for s in doc["sections"] for l in s["lines"] if l["label"].startswith(code.title())}
    assert basic[code.title()]["qty"] == "1" and basic[code.title() + " (CHT FLT)"]["rate"] == "2860.00"
    less = {l["label"][:30]: l for l in doc["less"]}
    assert [l["amount"] for l in doc["less"]] == ["-440.00", "-297.00"] and len(less) == 2
    # A = 2200 + 2860 + 150 x 2.5;  B = -737;  taxable 4698;  VAT 13 % (the test contract's tax, if any)
    assert doc["subtotal_a"] == "5435.00" and doc["subtotal_b"] == "-737.00" and doc["taxable"] == "4698.00"
    assert doc["total_words"].startswith("USD Four Thousand")
    r = c.get("/api/flight-logs/invoice.pdf", params={"station_id": str(world.station.id), "ids": ",".join(r["id"] for r in rec)})
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert amount(one_leg_load=True)["amount"] == "1683.00"              # 2200 - 220 - (2200 x 90% x 15% = 297)
    line = amount(flight_type="Charter", atb="NO_LOAD")
    assert line["amount"] == "4070.00" and len(line["adjustments"]) == 3  # 2640 + 50% of 2860
    assert amount(atb="LOAD")["amount"] == "4180.00"                     # 1980 + 100% of 2200 (double handling)
    assert amount(promo_period=True)["amount"] == "880.00"               # 2200 - 220 - 1100
    # A typed amount replaces the worked-out one
    rec = world.log_flights([world.row("H9099", services={code: "1"}, amounts={code: "2000"})], submit=False)[0]
    assert rec["amounts"] == {code: "2000.00"}
    line = {x["service_code"]: x for x in world.client(world.agent).get(f"/api/flight-logs/{rec['id']}/cost").json()
            ["by_contract"][0]["lines"]}[code]
    assert (line["amount"], line["worked_out"], line["typed"]) == ("2000.00", "1980.00", True)
    # The contract team switches the promotion off at this station, with a reason
    promo = next(a for a in world.db.query(RateAdjustment).filter_by(contract_id=world.contract.id, code="PROMO_GBIA_PKR"))
    team = world.user("CONTRACT_TEAM")
    world.db.commit()
    assert world.client(world.agent).patch(f"/api/admin/rate-adjustments/{promo.id}", json={
        "active": True, "reason": "x"}).status_code == 403
    r = world.client(team).patch(f"/api/admin/rate-adjustments/{promo.id}", json={"active": False, "reason": "No promotion here"})
    assert r.status_code == 200, r.text
    assert amount(promo_period=True)["amount"] == "1980.00"


def test_preview_cost_uses_draft_rates_and_marks_them(world):
    from app.models import RateVersion, ServiceType
    from datetime import date
    code = "DRAFTY" + world.station.code
    world.db.add(ServiceType(code=code, name="Draft priced", unit="per kg"))
    world.db.flush()
    world.db.add(RateVersion(contract_id=world.contract.id, service_code=code, unit_rate=Decimal("0.06"),
                             effective_from=date(2020, 1, 1), status="DRAFT", created_by=world.admin.id))
    world.db.commit()
    row = world.complete([world.row(services={"HANDLING": "1", code: "14470"})])[0]
    r = world.client(world.agent).post("/api/flight-logs/preview-cost", json={"station_id": str(world.station.id), "row": row})
    assert r.status_code == 200, r.text
    cost = r.json()["cost"]
    lines = {x["service_code"]: x for x in cost["by_contract"][0]["lines"]}
    assert lines[code]["amount"] == "868.20" and lines[code]["draft"] and cost["uses_draft_rates"]
    assert cost["total"] == "USD 1,868.20"
