import io

import pytest
from pydantic import ValidationError

from app.config import Settings

PROD = dict(app_env="production", database_url="postgresql+psycopg://u:longpass@db/afin", cookie_secure=True,
            secret_key="x" * 40, sentry_dsn="https://k@sentry.example/1", celery_always_eager=False,
            demo_login_enabled=False, _env_file=None)


def test_production_config_rejects_unsafe_values():
    Settings(**PROD)
    for bad in ({"demo_login_enabled": True}, {"secret_key": "change-me"}, {"cookie_secure": False},
                {"celery_always_eager": True}, {"sentry_dsn": ""}, {"allowed_origins": "*"},
                {"database_url": "postgresql+psycopg://afin:afin@db/afin"}, {"database_url": "sqlite:///x.db"}):
        with pytest.raises(ValidationError):
            Settings(**{**PROD, **bad})


def test_requires_sign_in_and_csrf_header(world):
    anon = world.client()
    assert anon.get("/api/home").status_code == 401
    assert anon.get("/api/auth/demo-users").status_code == 404  # demo sign-in disabled
    assert anon.post("/api/auth/demo-login", json={"user_id": str(world.admin.id)}).status_code == 404
    c = world.client(world.agent)
    c.headers.pop("X-Requested-With")
    assert c.post("/api/flight-logs/submit", json={"ids": []}).status_code == 400


def test_password_login_and_lockout(world, db):
    from app.security import hash_password
    world.agent.password_hash = hash_password("Correct-Horse-42")
    db.commit()
    c = world.client()
    for _ in range(5):
        assert c.post("/api/auth/login", json={"email": world.agent.email, "password": "wrong"}).status_code == 401
    # locked now, even with the right password
    assert c.post("/api/auth/login", json={"email": world.agent.email, "password": "Correct-Horse-42"}).status_code == 401
    db.refresh(world.agent)
    world.agent.locked_until = None
    db.commit()
    assert c.post("/api/auth/login", json={"email": world.agent.email, "password": "Correct-Horse-42"}).status_code == 200
    me = c.get("/api/auth/me").json()
    assert me["role"] == "STATION_AGENT" and [s["code"] for s in me["stations"]] == [world.station.code]


def test_role_permissions(world):
    saved = world.log_flights([world.row()], verify=False)
    assert world.client(world.agent).post(f"/api/flight-logs/{saved[0]['id']}/return", json={"reason": "abcdef"}).status_code == 403
    assert world.client(world.agent).get("/api/admin/rate-versions").status_code in (403, 405)
    for role_user in (world.agent, world.manager):
        c = world.client(role_user)
        assert c.get("/api/admin/audit").status_code == 403
        assert c.get("/api/admin/users").status_code == 403
        assert c.get("/api/admin/jobs").status_code == 403


def test_station_scope_on_list_detail_export(world):
    world.log_flights([world.row()])
    outsider = world.client(world.other_agent)
    sid, day = str(world.station.id), str(world.today)
    assert outsider.get("/api/flight-logs", params={"station_id": sid, "date_from": day, "date_to": day}).status_code == 404
    assert world.save([world.row("H9200")], user=world.other_agent).status_code == 404
    assert outsider.get("/api/flight-logs/export", params={"station_id": sid, "date_from": day, "date_to": day}).status_code == 404
    assert [s["id"] for s in outsider.get("/api/stations").json()] == [str(world.other_station.id)]
    insider = world.client(world.agent)
    assert insider.get("/api/flight-logs/export", params={"station_id": sid, "date_from": day, "date_to": day}).status_code == 200


def test_health(world):
    r = world.client().get("/api/health/ready")
    assert r.status_code == 200 and r.json()["checks"]["database"] == "ok"
