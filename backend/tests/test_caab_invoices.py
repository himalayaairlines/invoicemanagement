"""CAAB's own documents for Dhaka: the P7/P8 bill (a text PDF) and the scanned OW and FATT sheets, read and reconciled
against H9's transit and POB reports."""
from datetime import date
from pathlib import Path

import pytest

from app.services import caab_invoices as ci
from tests.test_transit_check import dac  # noqa: F401  (fixture)

DATA = Path(__file__).parent / "data"


def _total(rows, code):
    return sum(r["pax"] for r in rows if r["code"] == code), sum(float(r["amount"]) for r in rows if r["code"] == code)


def test_p7p8_bill():
    doc = ci.read((DATA / "caab_p7p8_sep2026.pdf").read_bytes())
    assert (doc["kind"], doc["month"], doc["invoice_no"], doc["warnings"]) == ("P7P8", date(2026, 9, 1), "0007/REV/IE-HIM/2610/119074", [])
    rows = ci.lines_for("P7P8", doc["details"], doc["month"])
    assert _total(rows, "CAAB_P7") == (418, 2090) and _total(rows, "CAAB_P7_NS") == (61, 610)
    assert _total(rows, "CAAB_P8") == (418, 2508) and _total(rows, "CAAB_P8_NS") == (61, 610)
    assert round(_total(rows, "CAAB_E5_P7")[1], 2) == 405 and round(_total(rows, "CAAB_E5_P8")[1], 2) == 467.70
    first = doc["details"]["flights"][0]
    assert (first["date"], first["flight"], first["fee_saarc"], first["fee_outside"]) == ("2026-09-16", "H9679", 115, 16)


@pytest.mark.parametrize("name,kind,codes", [
    ("caab_ow_oct2026.pdf", "OW", {"CAAB_OW_ASIA": (262, 655000), "CAAB_OW": (1830, 1830000)}),
    ("caab_fatt_oct2026.pdf", "FATT", {"CAAB_FATT_AREA2": (262, 1048000), "CAAB_FATT": (1830, 3660000)}),
])
def test_scanned_sheets(name, kind, codes):
    doc = ci.read((DATA / name).read_bytes())
    assert (doc["kind"], doc["month"]) == (kind, date(2026, 10, 1))
    assert doc["warnings"] == [] and not any(r.get("check") for r in doc["details"]["day_rows"])
    rows = ci.lines_for(kind, doc["details"], doc["month"])
    for code, want in codes.items():
        assert _total(rows, code) == want
    assert doc["details"]["total_row"]["pax"] == 2092


def test_import_reconcile_correct_and_remove(world, db, dac):
    station, agent, manager = dac
    _run(world, station, agent, manager)


def _run(world, station, agent, manager):
    base = {"flight_number": "H9679", "route_from": station.code, "route_to": "KTM", "scheduled_local": "16:30", "services": {}}
    rows = [{**base, "departure_date": d, "arrival_date": d, "pax_pob": p, "pax_transit": t}
            for d, p, t in (("2026-09-16", "131", "16"), ("2026-09-20", "41", "10"), ("2026-09-23", "178", "15"), ("2026-09-27", "128", "21"))]
    assert world.client(agent).put("/api/flight-logs/bulk", json={"station_id": str(station.id), "rows": rows}).status_code == 200
    c = world.client(manager)
    url = f"/api/stations/{station.id}/transit-check/2026-09"
    for kind, name in (("transit", "TR_SEP.xlsx"), ("pob", "POB_FOR_OCT_2026.xlsx")):
        assert c.post(url + f"/import?kind={kind}", files={"file": (name, (DATA / name).read_bytes(), "application/octet-stream")}).status_code == 200
    # The OW sheet is for October: refused here, with the month to import it into.
    wrong = c.post(url + "/invoice", files={"file": ("ow.pdf", (DATA / "caab_ow_oct2026.pdf").read_bytes(), "application/pdf")})
    assert wrong.status_code == 422 and wrong.json()["detail"]["month"] == "2026-10"
    up = c.post(url + "/invoice", files={"file": ("p7p8.pdf", (DATA / "caab_p7p8_sep2026.pdf").read_bytes(), "application/pdf")})
    assert up.status_code == 200, up.text
    rec = up.json()["reconciliation"]
    assert [d["kind"] for d in rec["invoices"]] == ["P7P8"]
    lines = {ln["code"]: ln for ln in rec["lines"]}
    # P7/P8 are compared; OW and FATT wait for their own sheets.
    assert lines["CAAB_OW"]["invoiced_pax"] is None and lines["CAAB_P7"]["invoiced_pax"] == 418
    assert lines["CAAB_P7_NS"]["expected_pax"] == 62 and lines["CAAB_P7_NS"]["invoiced_pax"] == 61
    # A flight corrected on the bill: its lines and the check are worked out again, and the change is in the history.
    details = rec["invoices"][0]["details"]
    details["flights"][0]["fee_outside"] = 17
    fixed = c.put(url + "/invoice/P7P8", json={"details": details, "note": "typo"})
    assert fixed.status_code == 200, fixed.text
    assert {ln["code"]: ln for ln in fixed.json()["reconciliation"]["lines"]}["CAAB_P7_NS"]["invoiced_pax"] == 62
    assert "tax_invoice.corrected" in {h["action"] for h in c.get(url + "/history").json()}
    assert c.delete(url + "/invoice/P7P8").json()["reconciliation"]["invoices"] == []


def test_embarkation_bill():
    doc = ci.read((DATA / "caab_emb_sep2026.pdf").read_bytes())
    assert (doc["kind"], doc["month"], doc["warnings"]) == ("EMB", date(2026, 9, 1), [])
    rows = ci.lines_for("EMB", doc["details"], doc["month"])
    assert _total(rows, "CAAB_BD") == (478, 239000) and _total(rows, "CAAB_E5_BD") == (478, 35850)


@pytest.mark.parametrize("name,kind,rates", [("caab_ow_sep2026.pdf", "OW", [2500, 1000]), ("caab_fatt_sep2026.pdf", "FATT", [4000, 2000, 6000])])
def test_september_scans(name, kind, rates):
    """Sep 2026: a scan border at the page edge, faint column rules, the area headings under a rule of their own, and a
    small NAME AREA table under the sheet."""
    doc = ci.read((DATA / name).read_bytes())
    d = doc["details"]
    assert (doc["kind"], doc["month"], len(d["day_rows"])) == (kind, date(2026, 9, 1), 30)
    # The OW scan has one mark on a day with no passengers (24 Sep), noted and set to 0; nothing else.
    assert doc["warnings"] == ([] if kind == "FATT" else [w for w in doc["warnings"] if w.startswith("Day 24: CHD 0-5Y read as")])
    assert len(doc["warnings"]) == (0 if kind == "FATT" else 1)
    assert d["total_row"]["ar1"] == 61 and d["total_row"]["ar2"] == 417 and d["rates"] == rates
    assert [(r["day"], r["ar1"], r["ar2"]) for r in d["day_rows"] if r["pax"]] == [(16, 16, 115), (20, 10, 31), (23, 15, 163), (27, 20, 108)]


def test_bill_page_one_and_sheet_marks():
    # Page 1 of the bill as printed: dates, and the amounts due if paid late (CAAB's figures).
    emb = ci.read((DATA / "caab_emb_sep2026.pdf").read_bytes())["details"]["bill"]
    assert (emb["submission_date"], emb["due_date"], emb["period_from"], emb["period_to"]) == ("04-Oct-2026", "31-Oct-2026", "01-Sep-2026", "30-Sep-2026")
    assert [(x["within"], x["pct"], x["amount"]) for x in emb["late"]] == [("30-Nov-2026", "1.00", "277598.50"), ("31-Jan-2027", "1.25", "278285.63")]
    # The September OW scan: a mark on 24 Sep (no passengers) read as CHD 8; the TOTAL row says 1, so it is 0.
    ow = ci.read((DATA / "caab_ow_sep2026.pdf").read_bytes())
    day24 = next(r for r in ow["details"]["day_rows"] if r["day"] == 24)
    assert day24["chd"] == 0 and sum(r["chd"] for r in ow["details"]["day_rows"]) == ow["details"]["total_row"]["chd"] == 1
    assert any("Day 24" in w for w in ow["warnings"])


def test_document_box_takes_only_its_document(world, db, dac):
    station, agent, manager = dac
    c = world.client(manager)
    url = f"/api/stations/{station.id}/transit-check/2026-09/invoice"
    r = c.post(url, data={"expect": "EMB"}, files={"file": ("ow.pdf", (DATA / "caab_ow_sep2026.pdf").read_bytes(), "application/pdf")})
    assert r.status_code == 422 and "not the Embarkation fee bill" in r.json()["detail"]
    r = c.post(url, data={"expect": "EMB"}, files={"file": ("emb.pdf", (DATA / "caab_emb_sep2026.pdf").read_bytes(), "application/pdf")})
    assert r.status_code == 200
    emb = next(v for v in r.json()["documents"] if v["kind"] == "EMB")
    assert emb["bill"]["due_date"] == "31-Oct-2026"
