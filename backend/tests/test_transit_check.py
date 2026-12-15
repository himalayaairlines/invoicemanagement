"""Dhaka transit check: H9's transit and POB reports against the station's flights."""
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import delete

import io

from openpyxl import Workbook

from app.models import Contract, DiscrepancyReview, RateVersion, TaxInvoice, TransitImport
from app.services import tax_reconcile as tr
from app.services import transit_check as tc

DATA = Path(__file__).parent / "data"
SEP = date(2026, 9, 1)


def test_reading_the_reports():
    rows, warnings = tc.parse_transit((DATA / "TR_SEP.xlsx").read_bytes(), SEP, "DAC")
    assert [(r["date"], r["sectors"]["DMM"], sum(r["sectors"].values())) for r in rows] == [
        ("2026-09-16", 16, 16), ("2026-09-20", 10, 10), ("2026-09-23", 15, 15), ("2026-09-27", 21, 21)]
    assert warnings == ["16 Sep 2025 read as 16 Sep 2026"]
    oct_rows, w = tc.parse_pob((DATA / "POB_FOR_OCT_2026.xlsx").read_bytes(), date(2026, 10, 1), "DAC")
    assert len(oct_rows) == 17 and oct_rows[0] == {"date": "2026-10-02", "flight": "H9679", "pob": 170} and w == []
    sep_rows, _ = tc.parse_pob((DATA / "POB_FOR_OCT_2026.xlsx").read_bytes(), SEP, "DAC")
    assert [r["pob"] for r in sep_rows] == [131, 41, 178, 128]
    with pytest.raises(tc.ReportError):
        tc.parse_transit((DATA / "POB_FOR_OCT_2026.xlsx").read_bytes(), SEP, "DAC")


@pytest.fixture
def dac(world, db, monkeypatch):
    station = world.new_station("Asia/Dhaka")
    monkeypatch.setitem(tc.SPLIT_STATIONS, station.code, tc.SPLIT_STATIONS["DAC"])
    agent = world.user("STATION_AGENT", stations=[station])
    manager = world.user("STATION_MANAGER", stations=[station])
    db.commit()
    yield station, agent, manager
    db.rollback()
    for model in (TransitImport, TaxInvoice, DiscrepancyReview):
        db.execute(delete(model).where(model.station_id == station.id))
    db.commit()


def test_check_lists_each_difference(world, db, dac):
    station, agent, manager = dac

    def flight(day, pob, sectors, services=None):
        return {"flight_number": "H9679", "route_from": station.code, "route_to": "KTM", "departure_date": day, "arrival_date": day,
                "aircraft_reg": "9N-ALM", "aircraft_type": "A320", "scheduled_local": "16:30", "actual_local": "16:35",
                "pax_pob": str(pob), "transit_sectors": sectors, "services": services or {}}

    rows = [
        flight("2026-09-16", 131, {"DMM": "16"}),                     # right
        flight("2026-09-20", 41, {"DMM": "8", "DXB": "2"}),           # transit by sector wrong, total right
        flight("2026-09-23", 175, {"DMM": "15"}),                     # POB wrong, so P2P wrong
        # 27 Sep not entered at all
    ]
    r = world.client(agent).put("/api/flight-logs/bulk", json={"station_id": str(station.id), "rows": rows})
    assert r.status_code == 200, r.text
    saved = r.json()["rows"]
    assert saved[1]["pax_transit"] == "10" and saved[1]["transit_sectors"] == {"DMM": "8", "DXB": "2"}

    c = world.client(manager)
    url = f"/api/stations/{station.id}/transit-check/2026-09"
    assert world.client(agent).post(url + "/import?kind=pob", files={"file": ("x.xlsx", b"", "application/octet-stream")}).status_code == 403
    up = c.post(url + "/import?kind=transit", files={"file": ("TR_SEP.xlsx", (DATA / "TR_SEP.xlsx").read_bytes(), "application/octet-stream")})
    assert up.status_code == 200, up.text
    up = c.post(url + "/import?kind=pob", files={"file": ("POB.xlsx", (DATA / "POB_FOR_OCT_2026.xlsx").read_bytes(), "application/octet-stream")})
    assert up.status_code == 200, up.text
    result = world.client(agent).get(url).json()
    errors = [(i["date"], i["message"]) for i in result["issues"] if i["level"] == "error"]
    assert errors == [
        ("2026-09-20", "Transit to DMM: entered 8, transit report 10 (difference -2)"),
        ("2026-09-20", "Transit to DXB: entered 2, transit report 0 (difference +2)"),
        ("2026-09-23", "POB entered 175, POB report 178 (difference -3)"),
        ("2026-09-23", "Non-transit pax: entered 160 (POB 175 - transit 15), H9 163 (POB report 178 - transit report 15) (difference -3)"),
        ("2026-09-27", "The transit report has 21 transit passenger(s) on this date, but no DAC-KTM departure is entered"),
        ("2026-09-27", "In the POB report (128 POB) but no DAC-KTM departure is entered in the system"),
    ]
    first = result["flights"][0]
    assert first["entered"]["p2p"] == 115 and first["report"]["p2p"] == 115 and first["errors"] == 0
    assert result["imports"]["TRANSIT"]["warnings"] == ["16 Sep 2025 read as 16 Sep 2026"]
    home = world.client(agent).get("/api/home").json()
    task = next(t for t in home["transit"] if t["station"]["id"] == str(station.id))
    assert (task["month"], task["errors"], task["days"], task["invoice"]) == ("2026-09-01", 6, 3, 0)
    pob = next(i for i in result["issues"] if i["kind"] == "pob")
    assert (pob["key"], pob["expected"], pob["entered"], pob["variance"], pob["status"]) == ("2026-09-23|679|pob", 178, 175, -3, "OPEN")


def test_transit_cannot_exceed_pob(world, db, dac):
    station, agent, _ = dac
    row = {"flight_number": "H9679", "route_from": station.code, "route_to": "KTM", "departure_date": "2026-09-16",
           "arrival_date": "2026-09-16", "scheduled_local": "16:30", "pax_pob": "10", "transit_sectors": {"DMM": "12"}, "services": {}}
    r = world.client(agent).put("/api/flight-logs/bulk", json={"station_id": str(station.id), "rows": [row]})
    assert r.status_code == 422 and "more than the total POB" in r.text


def _invoice(rows, number="CAAB/DAC/0925") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["CIVIL AVIATION AUTHORITY OF BANGLADESH"])
    ws.append([f"Invoice No: {number}"])
    ws.append([])
    ws.append(["SL", "Particulars", "No of Pax", "Rate", "Amount", "Currency"])
    for r in rows:
        ws.append(r)
    ws.append(["", "TOTAL", None, None, 1, ""])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_reading_an_invoice():
    number, rows, warnings = tr.parse_invoice(_invoice([
        [1, "OW - SAARC", 400, 1000, 400000, "BDT"],
        [2, "OW - Asia other than SAARC", 60, 2500, 150000, "BDT"],
        [3, "FATT (UT) Area-3", 400, 2000, 800000, "BDT"],
        [4, "FATT (UT) Area-2", 60, 4000, 240000, "BDT"],
        [5, "BD Embarkation", 460, 500, 230000, "BDT"],
        [6, "E5 VAT on BD", 460, 75, 34500, "BDT"],
        [7, "P7 Airport development fee", 470, 5, 2350, "USD"],
        [8, "E5 on P8", 460, 0.9, 400, "USD"],
        [9, "Something else", 3, 10, 30, "BDT"],
    ]), SEP)
    assert number == "CAAB/DAC/0925"
    assert [r["code"] for r in rows] == ["CAAB_OW", "CAAB_OW_ASIA", "CAAB_FATT", "CAAB_FATT_AREA2", "CAAB_BD", "CAAB_E5_BD",
                                         "CAAB_P7", "CAAB_E5_P8", None]
    assert warnings == ["Row 12: 460 x 0.9 = 414.00, but the amount billed is 400.00",
                        "Row 13: 'Something else' is not a known CAAB tax: shown under 'Not matched'"]
    with pytest.raises(tr.InvoiceError):
        tr.parse_invoice((DATA / "TR_SEP.xlsx").read_bytes(), SEP)
    # The template reads back as an (empty) invoice of every tax line.
    assert tr.map_code("CAAB_FATT_AREA2") == "CAAB_FATT_AREA2"


def test_invoice_reconciliation_statuses_and_audit_trail(world, db, dac):
    station, agent, manager = dac
    base = {"flight_number": "H9679", "route_from": station.code, "route_to": "KTM", "aircraft_reg": "9N-ALM", "aircraft_type": "A320",
            "scheduled_local": "16:30", "services": {}}
    rows = [{**base, "departure_date": "2026-09-16", "arrival_date": "2026-09-16", "pax_pob": "131", "pax_infant": "1",
             "transit_sectors": {"DMM": "16"}},
            {**base, "departure_date": "2026-09-20", "arrival_date": "2026-09-20", "pax_pob": "41", "pax_infant": "0",
             "transit_sectors": {"DMM": "10"}, "pax_saarc": "30"}]   # typed SAARC 30, but 41 - 10 = 31
    r = world.client(agent).put("/api/flight-logs/bulk", json={"station_id": str(station.id), "rows": rows})
    assert r.status_code == 200, r.text
    assert r.json()["rows"][1]["pax_saarc"] == "30"
    c = world.client(manager)
    url = f"/api/stations/{station.id}/transit-check/2026-09"
    result = c.get(url).json()
    saarc = next(i for i in result["issues"] if i["kind"] == "saarc")
    assert (saarc["expected"], saarc["entered"], saarc["variance"]) == (31, 30, -1)

    # Expected for the month (infants are not in the POB): SAARC 115 + 31 = 146; connecting 26; BD and P7 131 + 41 = 172.
    lines = {ln["code"]: ln for ln in result["reconciliation"]["lines"]}
    assert (lines["CAAB_OW"]["expected_pax"], lines["CAAB_OW_ASIA"]["expected_pax"], lines["CAAB_BD"]["expected_pax"],
            lines["CAAB_P7"]["expected_pax"]) == (146, 26, 172, 172)
    assert lines["CAAB_OW"]["invoiced_pax"] is None

    assert c.get(url + "/invoice-template").status_code == 200
    inv = _invoice([[1, "OW SAARC", 150, None, 150000, "BDT"], [2, "OW Asia other than SAARC", 26, None, 65000, "BDT"],
                    [3, "BD Embarkation", 171, None, 85500, "BDT"]])
    assert world.client(agent).post(url + "/invoice", files={"file": ("inv.xlsx", inv, "application/octet-stream")}).status_code == 403
    up = c.post(url + "/invoice", files={"file": ("CAAB_SEP.xlsx", inv, "application/octet-stream")})
    assert up.status_code == 200, up.text
    rec = up.json()["reconciliation"]
    ow = next(ln for ln in rec["lines"] if ln["code"] == "CAAB_OW")
    assert (ow["invoiced_pax"], ow["pax_variance"], ow["invoiced_amount"]) == (150, 4, "150000.00")
    assert rec["invoice"]["invoice_no"] == "CAAB/DAC/0925"
    inv_issue = next(i for i in up.json()["issues"] if i["key"] == "2026-09-01||inv-CAAB_OW")
    assert inv_issue["variance"] == 4 and inv_issue["source"] == "invoice"

    # Resolution: a note is needed to resolve; every change is in the audit trail; Home leaves resolved ones out.
    before = c.get("/api/home").json()
    n = next(t for t in before["transit"] if t["station"]["id"] == str(station.id))["errors"]
    assert c.put(url + "/review", json={"key": inv_issue["key"], "status": "RESOLVED"}).status_code == 422
    assert world.client(agent).put(url + "/review", json={"key": inv_issue["key"], "status": "INVESTIGATING"}).status_code == 403
    assert c.put(url + "/review", json={"key": inv_issue["key"], "status": "INVESTIGATING", "note": "Asked CAAB"}).status_code == 200
    done = c.put(url + "/review", json={"key": inv_issue["key"], "status": "RESOLVED", "note": "CAAB credit note CN-12 for 5 pax"})
    assert done.status_code == 200, done.text
    got = next(i for i in done.json()["issues"] if i["key"] == inv_issue["key"])
    assert (got["status"], got["note"]) == ("RESOLVED", "CAAB credit note CN-12 for 5 pax")
    after = c.get("/api/home").json()
    assert next(t for t in after["transit"] if t["station"]["id"] == str(station.id))["errors"] == n - 1
    trail = c.get(url + "/history", params={"key": inv_issue["key"]}).json()
    assert [(h["detail"]["from"], h["detail"]["to"]) for h in trail] == [("INVESTIGATING", "RESOLVED"), ("OPEN", "INVESTIGATING")]
    everything = c.get(url + "/history").json()
    assert {h["action"] for h in everything} == {"tax_invoice.imported", "discrepancy.status"}
    report = c.get(url + "/report.xlsx")
    assert report.status_code == 200 and report.content[:2] == b"PK"
    assert c.delete(url + "/invoice").status_code == 200


def test_expected_tax_uses_the_agreement_rates(world, db):
    from app.agreements import caab_dac_bdt, caab_dac_usd
    station = world.new_station("Asia/Dhaka")
    try:
        for mod in (caab_dac_bdt, caab_dac_usd):
            mod.load(db, station, world.admin)
        db.flush()
        check = {"flights": [{"date": "2026-09-16", "flight": "H9679", "flight_log_id": "x",
                              "entered": {"pob": 131, "transit": 16, "infant": 1},
                              "report": {"pob": 131, "transit": 16}, "lines": {"CAAB_OW": 115}}]}
        rec = tr.reconcile(db, station, SEP, check)
        lines = {ln["code"]: ln for ln in rec["lines"]}
        assert (lines["CAAB_OW"]["expected_pax"], lines["CAAB_OW"]["expected_amount"], lines["CAAB_OW"]["currency"]) == (115, "115000.00", "BDT")
        assert lines["CAAB_FATT_AREA2"]["expected_amount"] == "64000.00"      # 16 x 4,000
        assert lines["CAAB_BD"]["expected_amount"] == "65500.00"              # 131 x 500 (infants are not in the POB)
        assert (lines["CAAB_P7"]["expected_amount"], lines["CAAB_P7"]["currency"]) == ("655.00", "USD")   # 131 x 5
        assert lines["CAAB_OW"]["logged_pax"] == 115
        assert rec["totals"]["USD"]["expected"] == "1657.15"    # P7 655 + P8 786 + E5 98.25 + E5 117.90
    finally:
        db.rollback()


def test_e5_is_worked_out_as_vat_under_the_gross_total(world, db):
    from decimal import Decimal

    from app.agreements import caab_dac_bdt, caab_dac_usd
    from app.models import FlightLog, FlightService
    from app.services.costing import RateBook, cost_flight
    station = world.new_station("Asia/Dhaka")
    try:
        bdt = caab_dac_bdt.load(db, station, world.admin)[0]
        usd = caab_dac_usd.load(db, station, world.admin)[0]
        db.flush()
        day = date(2026, 10, 2)

        def cost(services):
            log = FlightLog(station_id=station.id, operating_date=day, flight_number="H9678", movement="DEP", aircraft_reg="",
                            aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False)
            log.services = [FlightService(service_code=c, vendor_id=v, quantity=Decimal(q), not_used=False, note="") for c, v, q in services]
            return {g["currency"]: g for g in cost_flight(RateBook(db, station.id, day, day, include_drafts=True), log)["by_contract"]}

        # The flight in the screenshot: OW 133 + 10, FATT 133 + 10, BD 144; P7 and P8 144. E5 is not logged: worked out.
        got = cost([("CAAB_OW", bdt.vendor_id, "133"), ("CAAB_OW_ASIA", bdt.vendor_id, "10"), ("CAAB_FATT", bdt.vendor_id, "133"),
                    ("CAAB_FATT_AREA2", bdt.vendor_id, "10"), ("CAAB_BD", bdt.vendor_id, "144"),
                    ("CAAB_P7", usd.vendor_id, "144"), ("CAAB_P8", usd.vendor_id, "144")])
        b, u = got["BDT"], got["USD"]
        assert (b["gross"], b["vat"], b["total"]) == ("536000.00", "10800.00", "546800.00")
        assert [(x["service_code"], x["amount"], x["vat"]) for x in b["lines"] if x.get("vat")] == [("CAAB_E5_BD", "10800.00", True)]
        assert (u["gross"], u["vat"], u["total"]) == ("1584.00", "237.60", "1821.60")
        # A flight logged before, with E5 at the passenger count: still worked out once.
        old = cost([("CAAB_BD", bdt.vendor_id, "144"), ("CAAB_E5_BD", bdt.vendor_id, "144")])["BDT"]
        assert (old["gross"], old["vat"], old["total"]) == ("72000.00", "10800.00", "82800.00")
        # The reconciliation expects E5 at 15% of the BD rate (75) on the same passengers.
        check = {"flights": [{"date": "2026-10-02", "flight": "H9678", "flight_log_id": "x", "entered": {"pob": 144, "transit": 10},
                              "report": {"pob": 144, "transit": 10}, "lines": {"CAAB_BD": 144}}]}
        lines = {ln["code"]: ln for ln in tr.reconcile(db, station, date(2026, 10, 1), check)["lines"]}
        assert (lines["CAAB_E5_BD"]["expected_amount"], lines["CAAB_E5_BD"]["rates"], lines["CAAB_E5_BD"]["logged_pax"]) == ("10800.00", ["75"], 144)
        assert lines["CAAB_E5_P8"]["expected_amount"] == "129.60"
    finally:
        db.rollback()


def test_outside_saarc_typed_in_the_grid_is_checked_as_a_total(world, db, dac):
    station, agent, manager = dac
    base = {"flight_number": "H9679", "route_from": station.code, "route_to": "KTM", "scheduled_local": "16:30", "services": {}}
    rows = [{**base, "departure_date": "2026-09-16", "arrival_date": "2026-09-16", "pax_pob": "131", "pax_transit": "16"},   # right
            {**base, "departure_date": "2026-09-20", "arrival_date": "2026-09-20", "pax_pob": "41", "pax_transit": "12"}]    # report 10
    assert world.client(agent).put("/api/flight-logs/bulk", json={"station_id": str(station.id), "rows": rows}).status_code == 200
    c = world.client(manager)
    url = f"/api/stations/{station.id}/transit-check/2026-09"
    c.post(url + "/import?kind=transit", files={"file": ("TR_SEP.xlsx", (DATA / "TR_SEP.xlsx").read_bytes(), "application/octet-stream")})
    c.post(url + "/import?kind=pob", files={"file": ("POB.xlsx", (DATA / "POB_FOR_OCT_2026.xlsx").read_bytes(), "application/octet-stream")})
    issues = [(i["date"], i["message"]) for i in c.get(url).json()["issues"] if i["date"] in ("2026-09-16", "2026-09-20") and i["level"] == "error"]
    assert issues == [("2026-09-20", "Transit pax (outside SAARC) entered 12, H9 transit report 10 (difference +2)"),
                      ("2026-09-20", "Non-transit pax: entered 29 (POB 41 - transit 12), H9 31 (POB report 41 - transit report 10) (difference -2)")]


def test_clear_the_month_and_wrong_year_reports(world, db, dac):
    station, agent, manager = dac
    c = world.client(manager)
    url = f"/api/stations/{station.id}/transit-check/2026-09"
    # The POB workbook has no September 2027 sheet: its 2026 dates are refused for September 2027.
    wrong = c.post(f"/api/stations/{station.id}/transit-check/2027-09/import?kind=pob",
                   files={"file": ("POB.xlsx", (DATA / "POB_FOR_OCT_2026.xlsx").read_bytes(), "application/octet-stream")})
    assert wrong.status_code == 422 and "Most dates in this report are in September 2026" in wrong.text
    for kind, name in (("transit", "TR_SEP.xlsx"), ("pob", "POB_FOR_OCT_2026.xlsx")):
        assert c.post(url + f"/import?kind={kind}", files={"file": (name, (DATA / name).read_bytes(), "application/octet-stream")}).status_code == 200
    assert world.client(agent).delete(url + "/imports").status_code == 403
    one = c.delete(url + "/imports", params={"kind": "pob"}).json()
    assert set(one["imports"]) == {"TRANSIT"}
    key = next(i["key"] for i in one["issues"])
    assert c.put(url + "/review", json={"key": key, "status": "INVESTIGATING", "note": ""}).status_code == 200
    cleared = c.delete(url + "/imports").json()
    assert cleared["imports"] == {} and cleared["by_status"]["INVESTIGATING"] == 0
    assert "transit.cleared" in {h["action"] for h in c.get(url + "/history").json()}
    assert c.delete(url + "/imports").status_code == 404


def _pdf(pages: list[tuple[str, list[list]]]) -> bytes:
    """A PDF with a heading and a ruled table per page, as a report saved to PDF from Excel looks."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle
    out = io.BytesIO()
    story = []
    for i, (head, rows) in enumerate(pages):
        if i:
            story.append(PageBreak())
        story.append(Paragraph(head, getSampleStyleSheet()["Heading2"]))
        t = Table([["" if v is None else (v.strftime("%d-%b-%Y") if hasattr(v, "strftime") else str(v)) for v in r] for r in rows])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
        story.append(t)
    SimpleDocTemplate(out, pagesize=landscape(A4)).build(story)
    return out.getvalue()


def _sheet_rows(name: str, sheet: str | None = None) -> list[list]:
    from openpyxl import load_workbook
    wb = load_workbook(DATA / name, data_only=True)
    ws = wb[sheet] if sheet else wb.worksheets[0]
    rows = [list(r) for r in ws.iter_rows(values_only=True) if any(v not in (None, "") for v in r)]
    width = max(len([v for v in r if v not in (None, "")]) and max(i for i, v in enumerate(r) if v not in (None, "")) + 1 for r in rows)
    return [r[:width] for r in rows]


def test_reports_and_invoice_imported_as_pdf(world, db, dac):
    from app.services import pdf_tables
    station, agent, manager = dac
    # The transit report and the September POB sheet, saved as PDF, read the same as the Excel files.
    tr_pdf = pdf_tables.workbook_from_pdf(_pdf([("H9 TRANSIT DETAILS", _sheet_rows("TR_SEP.xlsx"))]))
    assert tc.parse_transit(tr_pdf, SEP, "DAC")[0] == tc.parse_transit((DATA / "TR_SEP.xlsx").read_bytes(), SEP, "DAC")[0]
    from openpyxl import load_workbook
    sep_sheet = next(n for n in load_workbook(DATA / "POB_FOR_OCT_2026.xlsx", read_only=True).sheetnames if "SEP" in n.upper())
    pob_pdf = _pdf([(f"POB FOR {sep_sheet.strip()}", _sheet_rows("POB_FOR_OCT_2026.xlsx", sep_sheet))])
    rows, _ = tc.parse_pob(pdf_tables.workbook_from_pdf(pob_pdf), SEP, "DAC")
    assert [r["pob"] for r in rows] == [131, 41, 178, 128]
    # Through the page, with the CAAB invoice as PDF too.
    c = world.client(manager)
    url = f"/api/stations/{station.id}/transit-check/2026-09"
    assert c.post(url + "/import?kind=pob", files={"file": ("POB.pdf", pob_pdf, "application/pdf")}).status_code == 200
    inv = _pdf([("CIVIL AVIATION AUTHORITY OF BANGLADESH<br/>Invoice No: CAAB/DAC/0926",
                 [["SL", "Particulars", "No of Pax", "Rate", "Amount", "Currency"], [1, "OW - SAARC", 400, 1000, "400,000.00", "BDT"],
                  [2, "BD Embarkation", 460, 500, "230,000.00", "BDT"], ["", "TOTAL", "", "", "630,000.00", ""]])])
    up = c.post(url + "/invoice", files={"file": ("CAAB.pdf", inv, "application/pdf")})
    assert up.status_code == 200, up.text
    got = {ln["code"]: (ln["invoiced_pax"], ln["invoiced_amount"]) for ln in up.json()["reconciliation"]["lines"]}
    assert got["CAAB_OW"] == (400, "400000.00") and got["CAAB_BD"] == (460, "230000.00")
    assert up.json()["reconciliation"]["invoice"]["invoice_no"] == "CAAB/DAC/0926"
    # A PDF with no text (a scan) is refused with a clear message.
    from reportlab.pdfgen import canvas
    blank = io.BytesIO()
    cv = canvas.Canvas(blank)
    cv.rect(50, 50, 200, 200, fill=1)
    cv.save()
    scan = c.post(url + "/invoice", files={"file": ("scan.pdf", blank.getvalue(), "application/pdf")})
    assert scan.status_code == 422 and "scanned image" in scan.text


def test_delete_one_and_clear_all_discrepancies(world, db, dac):
    station, agent, manager = dac
    c = world.client(manager)
    url = f"/api/stations/{station.id}/transit-check/2026-09"
    body = c.post(url + "/import?kind=pob", files={"file": ("POB.xlsx", (DATA / "POB_FOR_OCT_2026.xlsx").read_bytes(), "application/octet-stream")}).json()
    keys = [i["key"] for i in body["issues"]]
    assert len(keys) == 4 and body["open_errors"] == 4
    one = c.put(url + "/review", json={"key": keys[0], "status": "DELETED", "note": ""}).json()
    assert one["open_errors"] == 3 and one["by_status"]["DELETED"] == 1
    assert world.client(agent).put(url + "/review/bulk", json={"keys": keys, "status": "DELETED"}).status_code == 403
    cleared = c.put(url + "/review/bulk", json={"keys": keys, "status": "DELETED", "note": "Wrong month imported"}).json()
    assert cleared["open_errors"] == 0 and cleared["by_status"]["DELETED"] == 4
    back = c.put(url + "/review", json={"key": keys[0], "status": "OPEN", "note": ""}).json()
    assert back["open_errors"] == 1
    trail = c.get(url + "/history", params={"key": keys[0]}).json()
    assert [(h["detail"]["from"], h["detail"]["to"]) for h in trail] == [("DELETED", "OPEN"), ("DELETED", "DELETED"), ("OPEN", "DELETED")] or \
        [(h["detail"]["from"], h["detail"]["to"]) for h in trail] == [("DELETED", "OPEN"), ("OPEN", "DELETED")]


def test_reconciliation_by_flight_for_one_tax(world, db, dac):
    station, agent, manager = dac
    base = {"flight_number": "H9679", "route_from": station.code, "route_to": "KTM", "scheduled_local": "16:30"}
    rows = [{**base, "departure_date": "2026-09-16", "arrival_date": "2026-09-16", "pax_pob": "131", "pax_transit": "16",
             "services": {}}]
    assert world.client(agent).put("/api/flight-logs/bulk", json={"station_id": str(station.id), "rows": rows}).status_code == 200
    rec = world.client(manager).get(f"/api/stations/{station.id}/transit-check/2026-09").json()["reconciliation"]
    f = rec["by_flight"][0]
    assert (f["date"], f["pob"], f["transit"], f["non_transit"], f["pob_from"]) == ("2026-09-16", 131, 16, 115, "entered")
    assert {k: f["taxes"]["CAAB_OW"][k] for k in ("expected", "logged", "variance", "invoiced")} == \
        {"expected": 115, "logged": 0, "variance": -115, "invoiced": None}
    assert f["taxes"]["CAAB_OW_ASIA"]["expected"] == 16 and f["taxes"]["CAAB_P7"]["expected"] == 131
