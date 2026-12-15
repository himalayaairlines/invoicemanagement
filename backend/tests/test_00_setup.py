"""First-run setup. Runs first, while the freshly migrated test database has no users."""
from sqlalchemy import func, select

from app.config import get_settings
from app.models import AuditLog, User
from app.security import COOKIE_NAME

CODE = "LOCAL-SETUP-7Q2K9"


def test_first_administrator_from_the_setup_code(db, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    assert db.execute(select(func.count()).select_from(User)).scalar_one() == 0
    c = TestClient(app, headers={"X-Requested-With": "afin"})
    # A username only, and a short number as a one-time password.
    body = {"setup_code": CODE, "full_name": "Administrator", "username": "Admin100", "password": "48151623"}

    # Turned off unless a setup code is configured.
    assert c.get("/api/auth/config").json()["setup_enabled"] is False
    assert c.post("/api/auth/setup", json=body).status_code == 404

    monkeypatch.setattr(get_settings(), "setup_code", CODE)
    cfg = c.get("/api/auth/config").json()
    assert cfg["needs_setup"] is True and cfg["setup_enabled"] is True
    assert c.post("/api/auth/setup", json={**body, "setup_code": "WRONG-CODE-1234"}).status_code == 403
    assert c.post("/api/auth/setup", json={**body, "password": "short"}).status_code == 422
    assert c.post("/api/auth/setup", json={k: v for k, v in body.items() if k != "username"}).status_code == 422
    r = c.post("/api/auth/setup", json=body)
    assert r.status_code == 200 and COOKIE_NAME in r.cookies
    me = c.get("/api/auth/me").json()
    assert (me["username"], me["email"], me["role"], me["all_stations"], me["demo"]) == ("Admin100", None, "ADMIN", True, None)

    # A weak first password is only a one-time password: nothing works until it is replaced.
    assert me["must_change_password"] is True
    assert c.get("/api/home").status_code == 403
    assert c.post("/api/auth/change-password", json={"current_password": "wrong-one", "new_password": "Strong-Admin-2026"}).status_code == 422
    assert c.post("/api/auth/change-password", json={"current_password": "48151623", "new_password": "1234567890"}).status_code == 422
    assert c.post("/api/auth/change-password", json={"current_password": "48151623", "new_password": "Strong-Admin-2026"}).status_code == 200
    assert c.get("/api/auth/me").json()["must_change_password"] is False
    assert c.get("/api/home").status_code == 200

    # Sign in by username, any letter case; the old password no longer works.
    fresh = TestClient(app, headers={"X-Requested-With": "afin"})
    assert fresh.post("/api/auth/login", json={"email": "admin100", "password": "48151623"}).status_code == 401
    assert fresh.post("/api/auth/login", json={"email": "ADMIN100", "password": "Strong-Admin-2026"}).status_code == 200

    # Only ever once.
    assert c.post("/api/auth/setup", json={**body, "username": "Second"}).status_code == 409
    assert c.get("/api/auth/config").json()["needs_setup"] is False
    assert db.execute(select(func.count()).select_from(AuditLog).where(AuditLog.action == "user.bootstrap_admin")).scalar_one() == 1

    # The empty system tells the administrator what to do first.
    home = c.get("/api/home").json()
    keys = [i["key"] for i in home["admin"]["checklist"]]
    assert keys[0] == "stations" and home["admin"]["done"] == 0


def test_administrator_controls_every_login(db):
    from fastapi.testclient import TestClient
    from app.main import app
    admin = TestClient(app, headers={"X-Requested-With": "afin"})
    assert admin.post("/api/auth/login", json={"email": "Admin100", "password": "Strong-Admin-2026"}).status_code == 200
    body = {"full_name": "Station Staff", "username": "ktm.staff1", "role": "STATION_AGENT", "password": "Welcome1"}
    r = admin.post("/api/admin/users", json=body)
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    assert admin.post("/api/admin/users", json={**body, "username": "KTM.STAFF1"}).status_code == 409    # names are unique, any case
    assert admin.post("/api/admin/users", json={k: v for k, v in body.items() if k != "username"}).status_code == 422

    staff = TestClient(app, headers={"X-Requested-With": "afin"})
    assert staff.post("/api/auth/login", json={"email": "ktm.staff1", "password": "Welcome1"}).status_code == 200
    assert staff.get("/api/auth/me").json()["must_change_password"] is True
    assert staff.get("/api/home").status_code == 403
    assert staff.post("/api/auth/change-password", json={"current_password": "Welcome1", "new_password": "Kathmandu-Desk-7"}).status_code == 200
    assert staff.get("/api/home").status_code == 200

    # Reset: a new temporary password, to be changed again; the person's own sessions continue only after changing it.
    assert admin.patch(f"/api/admin/users/{uid}", json={"password": "Reset-123"}).status_code == 200
    again = TestClient(app, headers={"X-Requested-With": "afin"})
    assert again.post("/api/auth/login", json={"email": "ktm.staff1", "password": "Reset-123"}).status_code == 200
    assert again.get("/api/auth/me").json()["must_change_password"] is True
    # Deactivate: signed out everywhere at once.
    assert admin.patch(f"/api/admin/users/{uid}", json={"active": False}).status_code == 200
    assert again.get("/api/auth/me").status_code == 401
    # Rename and add an email.
    me_id = admin.get("/api/auth/me").json()["id"]
    assert admin.patch(f"/api/admin/users/{uid}", json={"username": "ktm.staff01", "email": "Staff@Airline.example"}).json()["email"] == "staff@airline.example"
    assert admin.patch(f"/api/admin/users/{me_id}", json={"password": "Anything-1"}).status_code == 409
