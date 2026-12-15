import io
from datetime import timedelta

from openpyxl import Workbook
from sqlalchemy import func, select

from app.models import AuditLog, FlightLog


def count(db, station):
    db.expire_all()
    return db.execute(select(func.count()).select_from(FlightLog).where(FlightLog.station_id == station.id)).scalar_one()


def test_validation_errors_are_per_row_and_nothing_is_saved(world, db):
    rows = [world.row("H9100"),
            {**world.row("bad flight", scheduled_local="25:00", pax_adult="-1"), "route_from": "DOH", "route_to": "DXB"},
            world.row("H9100"), world.row("H9300", services={"GPU": "abc", "NOPE": "1"}),
            world.row("H9400", aircraft_reg="9N-XYZ")]
    r = world.save(rows)
    assert r.status_code == 422
    errors = r.json()["row_errors"]
    by_row = {i: {e["field"] for e in errors if e["index"] == i} for i in range(5)}
    assert by_row[0] == set()
    assert {"flight_number", "route_from", "scheduled_local", "pax_adult"} <= by_row[1]  # neither end is this station
    assert by_row[2] == {"flight_number"}  # duplicate of row 0
    assert by_row[3] == {"services.GPU", "services.NOPE"}
    assert by_row[4] == {"aircraft_reg"}   # not one of the airline's aircraft
    assert count(db, world.station) == 0


def test_movement_and_station_date_come_from_the_route(world):
    day = world.today
    arr = {**world.row("H9201"), "route_from": "DOH", "route_to": world.station.code,
           "departure_date": str(day - timedelta(days=1)), "arrival_date": str(day)}
    dep = {**world.row("H9202"), "route_from": world.station.code, "route_to": "DOH",
           "departure_date": str(day), "arrival_date": str(day)}
    r = world.client(world.agent).put("/api/flight-logs/bulk", json={"station_id": str(world.station.id), "rows": [arr, dep]})
    assert r.status_code == 200, r.text
    a, d = r.json()["rows"]
    assert (a["movement"], a["operating_date"]) == ("ARR", str(day))
    assert (d["movement"], d["operating_date"]) == ("DEP", str(day))
    # the registration fixes the aircraft type
    assert a["aircraft_type"] == "A320"
    r = world.save([{**world.row("H9203", aircraft_reg="9N-AJK", aircraft_type="")}])
    assert r.json()["rows"][0]["aircraft_type"] == "A319"
    # arrival before departure is refused
    bad = {**dep, "flight_number": "H9204", "arrival_date": str(day - timedelta(days=1))}
    r = world.client(world.agent).put("/api/flight-logs/bulk", json={"station_id": str(world.station.id), "rows": [bad]})
    assert r.status_code == 422 and r.json()["row_errors"][0]["field"] == "arrival_date"


def test_period_list_and_flight_search(world):
    for back, flight in ((0, "H9301"), (3, "H9302"), (10, "H9301")):
        world.log_flights([world.row(flight)], submit=False, day=world.today - timedelta(days=back))
    c = world.client(world.agent)
    params = {"station_id": str(world.station.id), "date_from": str(world.today - timedelta(days=5)),
              "date_to": str(world.today)}
    rows = c.get("/api/flight-logs", params=params).json()["rows"]
    assert sorted(r["flight_number"] for r in rows) == ["H9301", "H9302"]
    rows = c.get("/api/flight-logs", params={**params, "date_from": str(world.today - timedelta(days=30)), "q": "9301"}).json()["rows"]
    assert [r["flight_number"] for r in rows] == ["H9301", "H9301"]
    rows = c.get("/api/flight-logs", params={**params, "q": "H9301, h9302"}).json()["rows"]
    assert sorted(r["flight_number"] for r in rows) == ["H9301", "H9302"]
    assert c.get("/api/flight-logs", params={**params, "date_from": str(world.today - timedelta(days=200))}).status_code == 422


def test_times_are_optional_where_the_station_does_not_record_them(world, db):
    r = world.save([world.row(scheduled_local="", actual_local="")])
    assert r.status_code == 422 and r.json()["row_errors"][0]["field"] == "scheduled_local"
    world.station.record_times = False
    db.commit()
    saved = world.log_flights([world.row(scheduled_local="", actual_local="")])[0]
    assert saved["status"] == "VERIFIED" and saved["verified_by_name"] == "Sita Tamang"


def test_local_times_are_stored_in_utc(world):
    saved = world.log_flights([world.row(scheduled_local="23:50", actual_local="00:20")], submit=False)[0]
    # Kathmandu is UTC+05:45
    assert saved["scheduled_utc"].endswith("T18:05Z")
    assert saved["actual_utc"].endswith("T18:35Z")
    assert saved["actual_day_offset"] == 1 and saved["actual_local"] == "00:20"


def test_editing_a_saved_flight_needs_a_reason_and_is_audited(world, db):
    c = world.client(world.agent)
    payload = {"station_id": str(world.station.id)}
    saved = world.log_flights([world.row()], submit=False)[0]
    row = world.complete([world.row(pax_adult="149")])[0]
    r = c.put("/api/flight-logs/bulk", json={**payload, "rows": [{**row, "id": saved["id"], "version": saved["version"]}]})
    assert r.status_code == 422 and r.json()["row_errors"][0]["field"] == "edit_reason"
    # saving it unchanged needs no reason
    same = world.complete([world.row()])[0]
    r = c.put("/api/flight-logs/bulk", json={**payload, "rows": [{**same, "id": saved["id"], "version": saved["version"]}]})
    assert r.status_code == 200 and r.json()["rows"][0]["version"] == saved["version"]
    r = c.put("/api/flight-logs/bulk", json={**payload, "rows": [
        {**row, "id": saved["id"], "version": saved["version"], "edit_reason": "Load sheet corrected"}]})
    assert r.status_code == 200, r.text
    edited = r.json()["rows"][0]
    assert edited["pax_adult"] == 149
    # a stale copy is refused
    r = c.put("/api/flight-logs/bulk", json={**payload, "rows": [
        {**row, "id": saved["id"], "version": saved["version"], "edit_reason": "again"}]})
    assert r.status_code == 422 and "Changed by someone else" in r.text
    entry = db.execute(select(AuditLog).where(AuditLog.action == "flight_log.edited",
                                              AuditLog.entity_id == saved["id"])).scalar_one()
    assert entry.detail["reason"] == "Load sheet corrected"
    assert entry.detail["changes"]["pax_adult"] == [150, 149]


def test_verified_flight_can_be_edited_with_a_reason_and_must_be_verified_again(world):
    c = world.client(world.agent)
    done = world.log_flights([world.row()])[0]
    assert done["status"] == "VERIFIED"
    row = {**world.complete([world.row(services={"HANDLING": "1", "PAXSVC": "150"})])[0], "id": done["id"],
           "version": done["version"], "edit_reason": "PAX service recounted"}
    r = c.put("/api/flight-logs/bulk", json={"station_id": str(world.station.id), "rows": [row]})
    assert r.status_code == 200, r.text
    again = r.json()["rows"][0]
    assert again["status"] == "DRAFT" and again["verified_by_name"] == "" and again["services"]["PAXSVC"] == "150"


def test_station_verifies_by_typing_the_verifiers_name(world):
    agent = world.client(world.agent)
    a, b = world.log_flights([world.row("H9601"), world.row("H9602")], submit=False)
    r = agent.post("/api/flight-logs/verify", json={"ids": [a["id"], b["id"]]})
    assert r.status_code == 422  # the name is required
    r = agent.post("/api/flight-logs/verify", json={"ids": [a["id"], b["id"]], "verified_by_name": "  Ram   Thapa "})
    assert r.status_code == 200, r.text
    assert {x["status"] for x in r.json()["rows"]} == {"VERIFIED"}
    assert {x["verified_by_name"] for x in r.json()["rows"]} == {"Ram Thapa"}
    # staff of another station cannot verify these
    assert world.client(world.other_agent).post("/api/flight-logs/verify", json={
        "ids": [a["id"]], "verified_by_name": "Someone"}).status_code == 404
    # the sector manager can still return a verified record
    assert agent.post(f"/api/flight-logs/{a['id']}/return", json={"reason": "Wrong pax"}).status_code == 403
    back = world.client(world.manager).post(f"/api/flight-logs/{a['id']}/return", json={"reason": "Recount passengers"}).json()
    assert back["status"] == "RETURNED" and back["verified_by_name"] == ""


def test_services_used_and_not_used(world):
    manager = world.client(world.manager)
    draft = world.log_flights([world.row()], submit=False)[0]
    row = {**world.complete([world.row(services={"HANDLING": "1", "PAXSVC": "150"})])[0], "id": draft["id"],
           "version": draft["version"], "not_used": ["GPU"], "edit_reason": "Checked on the ramp"}
    r = manager.put("/api/flight-logs/bulk", json={"station_id": str(world.station.id), "rows": [row]})
    assert r.status_code == 422 and "Say why" in r.text      # a reason is required for "not used"
    row["service_notes"] = {"GPU": "Aircraft APU was running"}
    r = manager.put("/api/flight-logs/bulk", json={"station_id": str(world.station.id), "rows": [row]})
    assert r.status_code == 200, r.text
    saved = r.json()["rows"][0]
    assert saved["services"] == {"HANDLING": "1", "PAXSVC": "150"} and saved["not_used"] == ["GPU"]


def workbook(header, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_import_preview_shows_row_errors_and_commit_is_idempotent(world, db):
    c = world.client(world.agent)
    st, day = world.station.code, str(world.today)
    data = workbook(
        ["Flight", "Departure date", "Arrival date", "Departure from", "Arrival in", "Registration", "Scheduled (local)",
         "Actual (local)", "Total POB", "Nepali", "Infant", "Cargo in (kg)", "Cargo out (kg)", "Type of flt",
         "HANDLING", "PAXSVC", "Mystery"],
        [["H9501", day, day, "DOH", st, "9N-ALM", "08:00", "08:05", 120, 3, 1, 500, None, "Schedule", None, 124, "x"],
         ["H9502", day, day, st, "DOH", "9N-ALM", "9am", "", "many", 0, 0, None, None, "Charter", 1, None, None],
         ["H9503", day, day, st, "DOH", "9N-AJK", "11:30", "11:41", 130, 0, 0, None, 250, "VIP", 1, 130, None]])
    form = {"station_id": str(world.station.id)}
    r = c.post("/api/flight-logs/import/preview", data=form, files={"file": ("log.xlsx", data, "application/octet-stream")})
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["valid"], p["invalid"]) == (2, 1)
    assert any("Mystery" in m for m in p["problems"])
    bad = p["rows"][1]
    assert bad["excel_row"] == 3 and {e["field"] for e in bad["errors"]} == {"scheduled_local", "pax_pob"}
    assert bad["values"]["scheduled_local"] == "9am"  # the entered value is kept for correction
    assert count(db, world.station) == 0  # preview writes nothing

    body = {**form, "idempotency_key": p["file_sha256"][:40], "rows": [r["values"] for r in p["rows"]]}
    r = c.post("/api/flight-logs/import/commit", json=body)
    assert r.status_code == 422 and count(db, world.station) == 0  # all or nothing

    body["rows"] = [r["values"] for r in p["rows"] if not r["errors"]]
    first = c.post("/api/flight-logs/import/commit", json=body)
    assert first.status_code == 200 and first.json() == {"imported": 2, "date_from": day, "date_to": day, "replayed": False}
    again = c.post("/api/flight-logs/import/commit", json=body)
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert count(db, world.station) == 2
    rows = c.get("/api/flight-logs", params={"station_id": str(world.station.id), "date_from": day, "date_to": day}).json()["rows"]
    vip = next(x for x in rows if x["flight_number"] == "H9503")
    assert (vip["flight_type"], vip["cargo_out_kg"], vip["aircraft_type"]) == ("VIP", "250", "A319")

    r = c.post("/api/flight-logs/import/preview", data=form, files={"file": ("log.xlsx", b"not a workbook", "application/octet-stream")})
    assert r.status_code == 422


def test_station_sees_only_its_contracted_services(world, db):
    from app.models import ServiceType
    code = "ONLYOTHER" + world.station.code
    db.add(ServiceType(code=code, name="Elsewhere only", unit="each", aircraft_types=None))
    db.flush()
    from app.models import RateVersion
    from datetime import date, datetime, timezone
    from decimal import Decimal
    db.add(RateVersion(contract_id=world.other_contract.id, service_code=code, unit_rate=Decimal("5"), effective_from=date(2020, 1, 1),
                       status="APPROVED", approved_by=world.admin.id, approved_at=datetime.now(timezone.utc)))
    db.commit()
    c = world.client(world.agent)
    day = c.get("/api/flight-logs", params={"station_id": str(world.station.id), "date_from": str(world.today),
                                            "date_to": str(world.today)}).json()
    assert {s["code"] for s in day["services"]} == {"HANDLING", "PAXSVC", "GPU"}
    assert {s["rate"] for s in day["services"]} == {"1000", "2.5", "80"}
    r = world.save([world.row(services={code: "1"})])
    assert r.status_code == 422 and "not in any contract" in r.text


def test_service_limited_to_aircraft_type(world, db):
    from app.models import ServiceType
    db.get(ServiceType, "HANDLING").aircraft_types = "A320"
    db.commit()
    try:
        r = world.save([world.row(aircraft_reg="9N-AJK")])
        assert r.status_code == 422 and "is for A320 aircraft only" in r.text
        assert world.save([world.row(aircraft_reg="9N-ALV")]).status_code == 200
    finally:
        db.get(ServiceType, "HANDLING").aircraft_types = None
        db.commit()
