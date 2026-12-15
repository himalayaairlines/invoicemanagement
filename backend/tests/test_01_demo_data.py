"""Demo data in a real installation: load, try, remove exactly. Runs right after first-run setup,
while the database holds only the real administrator."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.main import app
from app.models import AuditLog, Contract, FlightLog, ServiceType, Station, User, Vendor


def admin_client():
    c = TestClient(app, headers={"X-Requested-With": "afin"})
    assert c.post("/api/auth/login", json={"email": "Admin100", "password": "Strong-Admin-2026"}).status_code == 200
    return c


def count(db, model, *where):
    db.expire_all()
    return db.execute(select(func.count()).select_from(model).where(*where)).scalar_one()


def test_load_try_and_remove_demo_data(db):
    admin = admin_client()
    st = admin.get("/api/admin/demo-data").json()
    assert st["loaded"] is False and st["can_load"] is True
    anon = TestClient(app, headers={"X-Requested-With": "afin"})
    assert anon.get("/api/auth/config").json()["demo_login_enabled"] is False

    r = admin.post("/api/admin/demo-data/load")
    assert r.status_code == 201, r.text
    c = r.json()["counts"]
    assert c["stations"] == 4 and c["invoices"] == 0 and c["flight_records"] > 100 and c["contracts"] == 8
    assert admin.post("/api/admin/demo-data/load").status_code == 409          # once only
    assert admin.get("/api/auth/me").json()["demo"] == "loaded"
    assert admin.get("/api/home").json()["admin"]["checklist"][0]["key"] == "demo"

    # Demo people can sign in to try each role; demo administrators cannot.
    cfg = anon.get("/api/auth/config").json()
    assert cfg["demo_login_enabled"] is True and cfg["demo_mode"] == "loaded"
    people = anon.get("/api/auth/demo-users").json()
    assert people and all(p["role"] != "ADMIN" for p in people)
    demo_admin = db.execute(select(User).where(User.is_demo.is_(True), User.role == "ADMIN")).scalars().first()
    assert anon.post("/api/auth/demo-login", json={"user_id": str(demo_admin.id)}).status_code == 404
    assert {p["role"] for p in people} == {"STATION_AGENT", "STATION_MANAGER", "CONTRACT_TEAM"}
    manager = next(p for p in people if p["role"] == "STATION_MANAGER")
    assert anon.post("/api/auth/demo-login", json={"user_id": manager["id"]}).status_code == 200
    assert anon.get("/api/home").json()["flights"]
    # A demo person cannot remove the demo data.
    assert anon.post("/api/admin/demo-data/remove", json={"confirm": "REMOVE DEMO DATA"}).status_code == 403

    # Removal needs the typed confirmation, then removes everything demo and nothing else.
    assert admin.post("/api/admin/demo-data/remove", json={"confirm": "yes"}).status_code == 422
    r = admin.post("/api/admin/demo-data/remove", json={"confirm": "remove demo data"})
    assert r.status_code == 200, r.text
    removed = r.json()["removed"]
    assert removed["stations"] == 4 and removed["people"] == 9 and removed["flight_records"] > 100
    for model in (Station, Vendor, FlightLog, Contract, ServiceType):
        assert count(db, model) == 0, model.__name__
    assert count(db, User, User.is_demo.is_(True)) == 0
    assert set(db.execute(select(User.username)).scalars()) == {"Admin100", "ktm.staff01"}   # real people kept
    assert count(db, AuditLog, AuditLog.action == "demo.removed") == 1
    assert count(db, AuditLog, AuditLog.action == "user.bootstrap_admin") == 1        # real history kept
    assert anon.get("/api/auth/me").status_code == 401                                 # demo session gone
    assert anon.get("/api/auth/config").json()["demo_login_enabled"] is False
    st = admin.get("/api/admin/demo-data").json()
    assert st["loaded"] is False and st["can_load"] is True
    assert admin.post("/api/admin/demo-data/remove", json={"confirm": "REMOVE DEMO DATA"}).status_code == 409

    # The history tables are append-only again for everyone else.
    with pytest.raises(Exception, match="append-only"):
        db.execute(text("DELETE FROM audit_log"))
    db.rollback()


def test_demo_cannot_be_mixed_into_real_data(db):
    admin = admin_client()
    assert admin.post("/api/admin/stations", json={"code": "PKR", "name": "Pokhara", "timezone": "Asia/Kathmandu"}).status_code == 201
    st = admin.get("/api/admin/demo-data").json()
    assert st["can_load"] is False and "no stations or vendors of its own" in st["load_blocked_reason"]
    assert admin.post("/api/admin/demo-data/load").status_code == 409
