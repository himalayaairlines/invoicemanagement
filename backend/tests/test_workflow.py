"""Flight records from station entry to the sector manager's verification, plus the database rules
and background-job safety that the rest of the system relies on."""
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import RateVersion


def _day(world, user):
    return world.client(user).get("/api/flight-logs", params={"station_id": str(world.station.id),
                                                              "date_from": str(world.today), "date_to": str(world.today)}).json()["rows"]


def test_station_to_sector_manager_verification(world):
    saved = world.log_flights([world.row("H9100")], verify=False)
    assert saved[0]["status"] == "SUBMITTED"
    mc = world.client(world.manager)
    # The manager returns a record with a reason; the station corrects and sends it again.
    assert mc.post(f"/api/flight-logs/{saved[0]['id']}/return", json={"reason": ""}).status_code == 422
    r = mc.post(f"/api/flight-logs/{saved[0]['id']}/return", json={"reason": "Check the GPU hours"})
    assert r.status_code == 200 and r.json()["status"] == "RETURNED"
    row = _day(world, world.agent)[0]
    assert row["return_reason"] == "Check the GPU hours"
    assert world.client(world.agent).post("/api/flight-logs/submit", json={"ids": [row["id"]]}).status_code == 200
    r = mc.post("/api/flight-logs/verify", json={"ids": [row["id"]], "verified_by_name": "Sita Tamang"})
    assert r.status_code == 200 and r.json()["rows"][0]["status"] == "VERIFIED"
    # Station staff cannot return; a manager of another station cannot see the record.
    assert world.client(world.agent).post(f"/api/flight-logs/{row['id']}/return", json={"reason": "abcdef"}).status_code == 403
    assert world.client(world.other_manager).post(f"/api/flight-logs/{row['id']}/return", json={"reason": "abcdef"}).status_code == 404


def test_invoice_and_finance_sections_are_gone(world):
    c = world.client(world.admin)
    for path in ("/api/invoices", "/api/finance/summary", "/api/finance/exports"):
        assert c.get(path).status_code == 404
    caps = c.get("/api/auth/me").json()["capabilities"]
    assert not [x for x in caps if x.startswith(("invoice.", "finance."))]
    body = {"full_name": "Old Role", "username": "old.role", "role": "HQ_REVIEWER", "password": "Long-enough-pass-1"}
    assert c.post("/api/admin/users", json=body).status_code == 422


def test_database_enforces_rules(world, db):
    # overlapping approved rates
    db.add(RateVersion(contract_id=world.contract.id, service_code="GPU", unit_rate=Decimal("90"), effective_from=date(2024, 1, 1),
                       status="APPROVED", approved_by=world.admin.id, approved_at=datetime.now(timezone.utc)))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    # history is append-only
    for stmt in ("UPDATE audit_log SET action = 'x'", "TRUNCATE audit_log"):
        with pytest.raises(Exception, match="append-only"):
            db.execute(text(stmt))
        db.rollback()


def test_rate_approval_needs_second_admin_and_closes_predecessor(world, db):
    a, b = world.client(world.admin), world.client(world.admin2)
    body = {"contract_id": str(world.contract.id), "service_code": "GPU", "unit_rate": "88", "effective_from": "2030-01-01"}
    rid = a.post("/api/admin/rate-versions", json=body).json()["id"]
    assert a.post(f"/api/admin/rate-versions/{rid}/approve").status_code == 403
    assert b.post(f"/api/admin/rate-versions/{rid}/approve").status_code == 200
    rates = [r for r in a.get("/api/admin/rate-versions", params={"q": world.contract.reference}).json() if r["service_code"] == "GPU"]
    assert {(r["effective_from"], r["effective_to"], r["status"]) for r in rates} == {
        ("2030-01-01", None, "APPROVED"), ("2020-01-01", "2029-12-31", "APPROVED")}
    rid2 = a.post("/api/admin/rate-versions", json={**body, "effective_from": "2025-01-01", "effective_to": "2025-12-31"}).json()["id"]
    assert b.post(f"/api/admin/rate-versions/{rid2}/approve").status_code == 409


def test_failed_job_is_visible_and_retryable(world, db, monkeypatch):
    from app import worker
    calls = {"n": 0}

    def flaky(session, args):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("simulated outage")
    monkeypatch.setitem(worker.HANDLERS, "test_job", flaky)
    job = worker.enqueue(db, "test_job", ref="abc")
    db.commit()
    assert worker.execute_job(job.id) is False
    admin = world.client(world.admin)
    failed = [j for j in admin.get("/api/admin/jobs", params={"status": "FAILED"}).json()["items"] if j["id"] == str(job.id)]
    assert len(failed) == 1 and "simulated outage" in failed[0]["last_error"]
    r = admin.post(f"/api/admin/jobs/{job.id}/retry")
    assert r.status_code == 200 and r.json()["status"] == "SUCCEEDED"
