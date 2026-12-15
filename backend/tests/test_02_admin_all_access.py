"""The administrator can use every function at every station, without being assigned to one."""
from app.deps import CAPABILITIES


def test_admin_has_every_capability_and_every_station(world):
    admin = world.user("ADMIN")                      # no station assignment
    world.db.commit()
    me = world.client(admin).get("/api/auth/me").json()
    assert set(me["capabilities"]) == set(CAPABILITIES)
    assert str(world.station.id) in {s["id"] for s in me["stations"]}


def test_admin_enters_sends_verifies_and_returns_flights(world):
    admin = world.user("ADMIN")
    world.db.commit()
    c = world.client(admin)
    r = world.save([world.row(flight="H9777")], user=admin)
    assert r.status_code == 200, r.text
    ids = [x["id"] for x in r.json()["rows"]]
    assert c.post("/api/flight-logs/submit", json={"ids": ids}).status_code == 200
    r = c.post("/api/flight-logs/verify", json={"ids": ids, "verified_by_name": "Admin check"})
    assert r.status_code == 200 and r.json()["rows"][0]["status"] == "VERIFIED"
    r = c.post(f"/api/flight-logs/{ids[0]}/return", json={"reason": "Check the passenger count"})
    assert r.status_code == 200 and r.json()["status"] == "RETURNED"
