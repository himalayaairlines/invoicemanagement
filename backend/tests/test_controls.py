"""Disputes and credit notes, missing invoices, month-end accruals, duplicates, expiry alerts and the dashboard."""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app.models import DiscrepancyRecord, FlightLog, FlightService, SummaryUpload
from app.services import controls
from app.services import station_summary as ss

@pytest.fixture(autouse=True)
def _drop_records(db):
    """Rows these tests add to the discrepancy record (committed for the API) do not stay for the other tests."""
    yield
    db.rollback()
    db.query(DiscrepancyRecord).filter(DiscrepancyRecord.upload_id.is_not(None)).delete()
    db.commit()


FILE = Path(__file__).parent / "data" / "dnata_dxb_nov2026.pdf"


def _setup(world, db, monkeypatch, commit=False):
    from app.agreements import dnata_dxb
    station = world.new_station("Asia/Dubai")
    monkeypatch.setitem(ss.FORMATS, (station.code, "GROUND_HANDLING"), ss.FORMATS[("DXB", "GROUND_HANDLING")])
    contract = dnata_dxb.load(db, station, world.admin)[0]
    if commit:                           # the API reads committed data: keep the agreement's own reference free
        contract.reference = f"TEST-DN-{station.code}"
    db.flush()

    def log(day, flight, movement, services):
        fl = FlightLog(station_id=station.id, operating_date=day, flight_number=flight, movement=movement, aircraft_reg="9N-ALM",
                       aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False,
                       route_from="KTM" if movement == "ARR" else station.code, route_to=station.code if movement == "ARR" else "KTM")
        fl.services = [FlightService(service_code=c, vendor_id=contract.vendor_id, quantity=Decimal(q), not_used=False, note="")
                       for c, q in services]
        db.add(fl)
    for day in (date(2026, 10, 5), date(2026, 11, 1)):
        log(day, "H9765", "ARR", [])
        log(day, "H9766", "DEP", [("DN_TURN_A320", "1")])
    r = ss.read_dnata(FILE.read_bytes())
    w = r.pop("warnings")
    up = SummaryUpload(station_id=station.id, kind="GROUND_HANDLING", invoice_no=r["invoice_no"], period_from=date(2026, 11, 1),
                       period_to=date(2026, 11, 30), data=r, warnings=w, file_name="dnata.pdf", uploaded_by=world.admin.id)
    db.add(up)
    db.commit() if commit else db.flush()
    return station, contract, up, r


def test_controls(world, db, monkeypatch):
    station, contract, up, r = _setup(world, db, monkeypatch)
    today = date(2026, 12, 18)
    # October has flights and no invoice: missing, and accrued at the agreement rates
    miss = [m for m in controls.missing_invoices(db, today) if m["station"]["code"] == station.code]
    assert [(m["period_from"], m["period_to"]) for m in miss] == [("2026-10-01", "2026-10-31")]
    assert miss[0]["agent"] == "dnata" and miss[0]["days_late"] == 38
    oct_ = next(x for x in controls.accruals(db, 2026, 10)["rows"] if x["station"]["code"] == station.code)
    assert oct_["flights_not_invoiced"] == 2 and Decimal(oct_["accrual"]) > 0 and oct_["currency"]
    nov = next(x for x in controls.accruals(db, 2026, 11)["rows"] if x["station"]["code"] == station.code)
    assert nov["fully_invoiced"] and nov["accrual"] == "0.00" and nov["invoices"] == 1
    # the same flights on a second invoice
    db.add(SummaryUpload(station_id=station.id, kind="GROUND_HANDLING", invoice_no="DXBPHI-OTHER", period_from=date(2026, 11, 1),
                         period_to=date(2026, 11, 30), data=r, warnings=[], file_name="again.pdf", uploaded_by=world.admin.id))
    db.flush()
    dups = [d for d in controls.duplicates(db) if d["station"]["code"] == station.code]
    assert any(d["type"] == "Same flight on two invoices" and len(d["uploads"]) == 2 for d in dups)
    # an agreement ending in 30 days, a guarantee that ended yesterday
    contract.valid_to = date.today() + timedelta(days=30)
    contract.guarantee_until = date.today() - timedelta(days=1)
    contract.guarantee_note = "NPR 1,000,000, Nabil Bank"
    db.flush()
    exp = [e for e in controls.expiries(db) if e["station"]["code"] == station.code]
    assert {(e["what"], e["expired"]) for e in exp} == {("Agreement", False), ("Bank guarantee", True)}


def test_disputes_and_dashboard(world, db, monkeypatch):
    station, contract, up, r = _setup(world, db, monkeypatch, commit=True)
    c = world.client(world.admin)
    made = c.post("/api/disputes", json={"upload_id": str(up.id), "line": "Turnaround handling", "amount": "1500.00",
                                         "reason": "3 Nov not operated"})
    assert made.status_code == 201, made.text
    d = made.json()
    assert d["status"] == "OPEN" and d["currency"] == contract.currency and d["invoice_no"] == up.invoice_no
    url = f"/api/disputes/{d['id']}"
    assert c.put(url, json={"status": "RAISED"}).json()["raised_on"] == date.today().isoformat()
    assert c.put(url, json={"status": "CREDITED"}).status_code == 422          # needs the credit note
    done = c.put(url, json={"status": "CREDITED", "credit_note_no": "CN-7781", "credit_amount": "1450.00",
                            "agent_reply": "Agreed, less the GPU"}).json()
    assert done["status"] == "CREDITED" and done["credit_date"] == date.today().isoformat()
    # a dispute raised on its own gets a row of the discrepancy record, which follows it
    rec = next(r for r in c.get("/api/discrepancy-record").json()["records"] if r["station_code"] == station.code[:3]
               and "Turnaround handling" in r["discrepancy"])
    assert rec["outcome"] == "PARTLY" and rec["recovered_amount"] == "1450.00" and "CN-7781" in rec["credit_note"]
    assert rec["status"] == "DONE" and rec["expected_amount"] == "1500.00"
    reg = c.get(f"/api/disputes?station_id={station.id}").json()
    assert reg["totals"] == [{"currency": contract.currency, "disputed": "1500.00", "open": "0.00", "recovered": "1450.00",
                              "count": 1, "open_count": 0}]
    assert c.get(f"/api/disputes/register.xlsx?station_id={station.id}").content[:2] == b"PK"
    # a disputed invoice cannot be removed
    q = "?kind=GROUND_HANDLING&date_from=2026-11-01&date_to=2026-11-30"
    assert c.delete(f"/api/stations/{station.id}/summary/upload/{up.id}{q}").status_code == 409
    s = c.get(f"/api/stations/{station.id}/summary{q}").json()
    assert [x["credit_note_no"] for x in s["disputes"]] == ["CN-7781"]
    dash = c.get("/api/dashboard").json()
    mine = next(x for x in dash["stations"] if x["code"] == station.code)
    assert mine["invoices"] == 1 and mine["missing"] >= 1 and mine["level"] == "red"
    assert any(m["currency"] == contract.currency and m["recovered"] == "1450.00" for m in dash["money"])
    assert c.get("/api/controls/accruals?month=2026-10").json()["month"] == "2026-10"
    assert c.get("/api/controls/accruals.xlsx?month=2026-10").content[:2] == b"PK"
    assert world.client(world.agent).get("/api/dashboard").status_code == 403
    assert world.client(world.agent).post("/api/disputes", json={"upload_id": str(up.id), "line": "x", "amount": "1"}).status_code == 403


def test_raise_discrepancy_into_the_record(world, db, monkeypatch):
    station, contract, up, r = _setup(world, db, monkeypatch, commit=True)
    c = world.client(world.admin)
    q = "?kind=GROUND_HANDLING&date_from=2026-11-01&date_to=2026-11-30"
    base = f"/api/stations/{station.id}/summary"
    s = c.get(base + q).json()
    assert s["raise_to"] == "DNATA" and s["currency"] == contract.currency
    out = c.post(f"{base}/upload/{up.id}/raise{q}", json={"raised_to": "DNATA", "mailed": True,
        "mail_text": "Subject: Invoice ...\n\nDear DNATA team,", "lines": [
            {"line": "Turnaround handling (A320)", "amount": "1200.00"}, {"line": "Additional Crew Transport", "amount": "300.00"}]})
    assert out.status_code == 200, out.text
    got = out.json()
    assert [x["status"] for x in got["disputes"]] == ["RAISED", "RAISED"]
    assert got["uploads"][0]["remarks"].startswith("Discrepancy raised with DNATA on")
    rec = next(x for x in c.get("/api/discrepancy-record").json()["records"] if x["id"] == got["disputes"][0]["record_id"])
    assert rec["raised_to"] == "DNATA" and rec["expected_amount"] == "1500.00" and rec["outcome"] == "OPEN"
    assert rec["action_taken"].startswith("Mailed to DNATA on") and rec["mail_text"].startswith("Subject:")
    assert rec["status"] == "PENDING" and station.code in rec["discrepancy"]
    # one line credited, the other rejected: partly recovered, done
    a, b = got["disputes"]
    c.put(f"/api/disputes/{a['id']}", json={"status": "CREDITED", "credit_note_no": "CN-1", "credit_amount": "1200.00"})
    c.put(f"/api/disputes/{b['id']}", json={"status": "REJECTED", "agent_reply": "Bus was used"})
    rec = next(x for x in c.get("/api/discrepancy-record").json()["records"] if x["id"] == a["record_id"])
    assert (rec["outcome"], rec["recovered_amount"], rec["status"]) == ("PARTLY", "1200.00", "DONE")
    assert "CN-1" in rec["credit_note"] and "Rejected: Additional Crew Transport (Bus was used)" in rec["credit_note"]
