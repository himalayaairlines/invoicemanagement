"""The CAAB passenger reconciliation (Dhaka): flight log, H9 DAC detail and CAAB's documents, date by date."""
from pathlib import Path

from openpyxl import load_workbook
import io

import pytest

from app.agreements import caab_dac_bdt, caab_dac_usd
from tests.test_charge_note import _unload
from tests.test_transit_check import dac  # noqa: F401  (fixture)

DATA = Path(__file__).parent / "data"
SEP = (("2026-09-16", "131", "16"), ("2026-09-20", "41", "10"), ("2026-09-23", "178", "15"), ("2026-09-27", "128", "21"))


@pytest.fixture
def rates(world, db, dac):
    """The CAAB agreements (BDT and USD) at the test station: the expected tax is worked out at their rates."""
    station = dac[0]
    for mod in (caab_dac_bdt, caab_dac_usd):
        _unload(db, mod.CONTRACT_REF)
        mod.load(db, station, world.admin)
    db.commit()
    yield
    for mod in (caab_dac_bdt, caab_dac_usd):
        _unload(db, mod.CONTRACT_REF)


def _log(world, station, agent, days=SEP):
    base = {"flight_number": "H9679", "route_from": station.code, "route_to": "KTM", "scheduled_local": "16:30", "services": {}}
    rows = [{**base, "departure_date": d, "arrival_date": d, "pax_pob": p, "pax_transit": t} for d, p, t in days]
    assert world.client(agent).put("/api/flight-logs/bulk", json={"station_id": str(station.id), "rows": rows}).status_code == 200


def _doc(c, url, name):
    r = c.post(url + "/invoice", files={"file": (name, (DATA / name).read_bytes(), "application/pdf")})
    assert r.status_code == 200, r.text


def test_pending_then_reconciled(world, db, dac, rates):
    station, agent, manager = dac
    _log(world, station, agent)
    c = world.client(manager)
    url = f"/api/stations/{station.id}/transit-check/2026-09"
    rec = url + "/caab-reconciliation"

    # Only the flight log: every date is pending, the system figures are filled from the flight log.
    d = c.get(rec).json()
    assert [r["status"] for r in d["rows"]] == ["Pending"] * 4
    r27 = d["rows"][3]
    assert (r27["date"], r27["system"]["pob"], r27["system"]["non_saarc"], r27["system"]["saarc"]) == ("2026-09-27", 128, 21, 107)
    assert r27["checks"]["h9"] == "pending" and r27["checks"]["caab"] == "pending"

    # Only CAAB's P7/P8 bill (no H9 detail yet): reconciled against the flight log; 27 Sep is a discrepancy.
    _doc(c, url, "caab_p7p8_sep2026.pdf")
    d = c.get(rec).json()
    by = {r["date"]: r for r in d["rows"]}
    assert by["2026-09-16"]["status"] == "Pending" and by["2026-09-16"]["checks"]["caab"] == "partly"
    assert by["2026-09-27"]["status"] == "Discrepancy"
    assert by["2026-09-27"]["caab"] == {"total": 128, "area1": 20, "area2": 108, "source": "ADS bill (P7/P8)"}
    assert {"caab_area1", "caab_area2"} <= set(by["2026-09-27"]["bad"])
    # P7+P8 on 27 Sep: CAAB 20 x 20 + (108 + 1 infant) x 11 = 1599; expected 21 x 20 + (107 + 0) x 11 = 1597
    assert by["2026-09-27"]["billed"]["USD"] == "1599.00"

    # The H9 detail and the other three documents.
    for kind, name in (("transit", "TR_SEP.xlsx"), ("pob", "POB_FOR_OCT_2026.xlsx")):
        assert c.post(url + f"/import?kind={kind}", files={"file": (name, (DATA / name).read_bytes(), "application/octet-stream")}).status_code == 200
    for name in ("caab_emb_sep2026.pdf", "caab_ow_sep2026.pdf", "caab_fatt_sep2026.pdf"):
        _doc(c, url, name)
    d = c.get(rec).json()
    by = {r["date"]: r for r in d["rows"]}
    assert d["sources"]["caab_pending"] == []
    for day in ("2026-09-16", "2026-09-20", "2026-09-23"):
        assert by[day]["status"] == "Matched", (day, by[day]["differences"], by[day]["missing"])
    r27 = by["2026-09-27"]
    assert r27["status"] == "Discrepancy"
    assert r27["h9"] == {"pob": 128, "non_saarc": 21, "saarc": 107}
    assert r27["caab"]["source"] == "OW sheet" and (r27["caab"]["area1"], r27["caab"]["area2"]) == (20, 108)
    # OW: 20 x 2500 + 108 x 1000 = 158,000 billed; expected 21 x 2500 + 107 x 1000 = 159,500
    assert any("OW travel tax: billed BDT 158,000.00, expected BDT 159,500.00" in x for x in r27["differences"])
    s = d["summary"]
    assert (s["pax"]["sys_pob"], s["pax"]["caab_total"], s["pax"]["caab_area1"], s["pax"]["h9_non_saarc"]) == (478, 478, 61, 62)
    taxes = {t["tax"]: t for t in s["taxes"]}
    assert taxes["FATT (foreign air travel tax)"]["billed"] == "1078000.00" and taxes["FATT (foreign air travel tax)"]["expected"] == "1080000.00"
    assert taxes["BD embarkation fee"]["billed"] == "239000.00" and taxes["E5 VAT on BD"]["billed"] == "35850.00"
    assert r27["pax_variance"] == {"total": 0, "non_saarc": -1, "saarc": 1, "against": "system"}
    assert (s["pax"]["var_total"], s["pax"]["var_non_saarc"], s["pax"]["var_saarc"]) == (0, -1, 1)
    assert d["counts"] == {"Matched": 3, "Discrepancy": 1, "Pending": 0, "Missing Record": 0}

    # Verify: a Matched date at once; a discrepancy only with a remark.
    assert c.post(rec + "/verify-matched").json()["verified"] == 3
    bad = c.put(rec + "/2026-09-27", json={"verify": True})
    assert bad.status_code == 422
    ok = c.put(rec + "/2026-09-27", json={"remarks": "Raised with CAAB: 1 transit pax billed as SAARC", "verify": True}).json()
    r27 = {r["date"]: r for r in ok["rows"]}["2026-09-27"]
    assert r27["verified"] and r27["remarks"].startswith("Raised with CAAB") and ok["verified"] == 4

    # The system's figures changed here (the flight log stays): the date is reconciled again, and must be verified again.
    ch = c.put(rec + "/2026-09-27", json={"system": {"non_saarc": 20}}).json()
    r27 = {r["date"]: r for r in ch["rows"]}["2026-09-27"]
    assert (r27["system"]["non_saarc"], r27["system"]["saarc"], r27["system"]["flight_log"]["non_saarc"]) == (20, 108, 21)
    assert r27["system"]["changed"] == ["non_saarc", "saarc"]
    assert r27["verified"] is None and r27["verified_before"]
    assert any("Non-SAARC: H9 21, system 20" in x for x in r27["differences"])
    back = c.put(rec + "/2026-09-27", json={"reset_system": True}).json()
    assert {r["date"]: r for r in back["rows"]}["2026-09-27"]["system"]["non_saarc"] == 21
    assert {"caab_rec.changed", "caab_rec.verified"} <= {h["action"] for h in c.get(url + "/history").json()}

    # Excel export.
    wb = load_workbook(io.BytesIO(c.get(url + "/caab-reconciliation.xlsx").content))
    ws = wb.active
    heads = [x.value for x in ws[5]]
    assert heads[:15] == ["Date", "Flight", "System POB", "System Non-SAARC", "System SAARC", "H9 Non-SAARC",
                          "H9 SAARC", "H9 Total POB", "CAAB Area 1", "CAAB Area 2", "CAAB Total Pax", "Pax Variance Total",
                          "Pax Variance Non-SAARC", "Pax Variance SAARC", "Status"]
    assert ws.cell(row=10, column=1).value == "Monthly total" and ws.cell(row=10, column=3).value == 478

    # A station agent may review and verify; a date with no flight in the flight log cannot have its figures typed here.
    assert world.client(agent).put(rec + "/2026-09-16", json={"remarks": "ok"}).status_code == 200


def test_missing_record(world, db, dac, rates):
    station, agent, manager = dac
    _log(world, station, agent, SEP[:3])         # 27 Sep not entered in the flight log
    c = world.client(manager)
    url = f"/api/stations/{station.id}/transit-check/2026-09"
    _doc(c, url, "caab_ow_sep2026.pdf")
    by = {r["date"]: r for r in c.get(url + "/caab-reconciliation").json()["rows"]}
    assert by["2026-09-27"]["status"] == "Missing Record"
    assert by["2026-09-27"]["system"] is None and by["2026-09-27"]["missing"] == ["Not in the flight log (no DAC-KTM departure entered)"]
    # Billed by CAAB with nothing expected: the whole amount is the variance.
    assert by["2026-09-27"]["variance"]["BDT"] == "158000.00"
    r = c.put(url + "/caab-reconciliation/2026-09-27", json={"system": {"pob": 128}})
    assert r.status_code == 422 and "flight log" in r.json()["detail"]
    assert c.put(url + "/caab-reconciliation/2026-10-01", json={"remarks": "x"}).status_code == 422


def test_figures_entered_by_hand(world, db, dac, rates):
    station, agent, manager = dac
    _log(world, station, agent, SEP[3:])                   # 27 Sep only, nothing imported
    c = world.client(manager)
    rec = f"/api/stations/{station.id}/transit-check/2026-09/caab-reconciliation"
    assert c.get(rec).json()["rows"][0]["status"] == "Pending"
    # H9's and CAAB's figures for 27 Sep typed from the papers, and the OW tax CAAB billed.
    bad = c.put(rec + "/2026-09-27", json={"manual": {"caab_total": 128, "caab_area1": 20, "caab_area2": 100}})
    assert bad.status_code == 422 and "Area 1 20 + Area 2 100" in bad.json()["detail"]
    d = c.put(rec + "/2026-09-27", json={"manual": {"h9_pob": 128, "h9_non_saarc": 21, "caab_total": 128, "caab_area1": 20,
                                                     "caab_area2": 108, "billed_ow": "158,000"}}).json()
    r = d["rows"][0]
    assert r["h9"] == {"pob": 128, "non_saarc": 21, "saarc": 107} and r["caab"]["source"] == "figures entered by hand"
    assert r["checks"]["h9"] == "entered by hand" and r["checks"]["caab"] == "entered by hand"
    assert r["status"] == "Discrepancy" and r["billed"] == {"BDT": "158000.00"} and r["variance"] == {"BDT": "-1500.00"}
    ow = next(t for t in d["summary"]["taxes"] if t["tax"] == "OW travel tax")
    assert (ow["document"], ow["billed"], ow["expected"]) == ("entered by hand", "158000.00", "159500.00")
    # A date that is in no source yet is added by entering its figures.
    added = c.put(rec + "/2026-09-30", json={"manual": {"caab_total": 50}}).json()
    r30 = next(x for x in added["rows"] if x["date"] == "2026-09-30")
    assert r30["status"] == "Missing Record" and r30["caab"]["total"] == 50
    # An imported document takes the place of what was typed.
    _doc(c, f"/api/stations/{station.id}/transit-check/2026-09", "caab_ow_sep2026.pdf")
    r = next(x for x in c.get(rec).json()["rows"] if x["date"] == "2026-09-27")
    assert r["caab"]["source"] == "OW sheet" and r["checks"]["caab"] == "partly"
