"""A station with no invoice layout of its own (Dammam here): the invoice in the standard layout, uploaded in the
summary and reconciled with the flight log."""
import io
from datetime import date

from openpyxl import load_workbook

from app.agreements import sgs_dmm
from app.services import standard_invoice as si
from tests.test_charge_note import _unload


def test_standard_invoice_upload_and_reconcile(world, db):
    _unload(db, sgs_dmm.CONTRACT_REF)
    station = world.new_station("Asia/Riyadh")
    sgs_dmm.load(db, station, world.admin)
    agent = world.user("STATION_AGENT", stations=[station])
    db.commit()
    row = world.row("H9601", services={"SGS_PUSHBACK": "1", "SGS_TOILET": "1"})
    assert world.save([row], station=station, day=date(2026, 12, 10), user=agent).status_code == 200

    c = world.client(world.admin)
    url = f"/api/stations/{station.id}/summary"
    q = "?kind=GROUND_HANDLING&date_from=2026-12-10&date_to=2026-12-16"
    d = c.get(url + q).json()
    assert d["format"]["standard"] is True and d["format"]["accept"] == ".xlsx,.pdf"

    # The template: the agreement's services to pick from.
    wb = load_workbook(io.BytesIO(c.get(url + "/template.xlsx" + q).content))
    names = [r[0] for r in wb["Services"].iter_rows(min_row=2, values_only=True)]
    assert "Push back (including tow bar, if available)" in names and "Lavatory services" in names

    # The invoice entered in it: push back as billed, lavatory twice (once in the flight log), and a service not in the agreement.
    ws = wb["Invoice"]
    ws["B2"] = "SGS/DMM/1234"
    for r, (svc, qty, rate) in enumerate((("Push back (including tow bar, if available)", 1, 500), ("Lavatory service", 2, 290),
                                          ("Catering loading", 1, 100)), start=7):
        ws.cell(row=r, column=1, value=date(2026, 12, 10))
        ws.cell(row=r, column=2, value="H9 601")
        ws.cell(row=r, column=5, value=svc)
        ws.cell(row=r, column=6, value=qty)
        ws.cell(row=r, column=7, value=rate)
        ws.cell(row=r, column=8, value=qty * rate)
    for r in range(10, 507):
        ws.cell(row=r, column=8, value=None)
    buf = io.BytesIO()
    wb.save(buf)
    up = c.post(url + "/upload" + q, files={"file": ("sgs.xlsx", buf.getvalue(), "application/octet-stream")})
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["uploads"][0]["invoice_no"] == "SGS/DMM/1234" and body["turnarounds_on_invoice"] == 1
    lines = {l["description"]: l for l in body["lines"]}
    assert not lines["Push back (including tow bar, if available)"]["flag"]
    lav = lines["Lavatory services"]
    assert lav["flag"] and lav["uploaded"]["qty"] == "2" and lav["system"]["qty"] == "1"
    assert any("Lavatory service" in r for r in lav["remarks"])            # matched from the invoice's own wording
    assert lines["Catering loading"]["flag"] and lines["Catering loading"]["system"] is None
    assert any("not a service in the agreement" in w for w in body["uploads"][0]["warnings"])
    # Home tells the administrators.
    alert = next(x for x in c.get("/api/home").json()["summary"] if x["station"]["code"] == station.code)
    assert alert["lines"] == body["differences"] and alert["invoice_no"] == "SGS/DMM/1234"
    _unload(db, sgs_dmm.CONTRACT_REF)


def test_reading_lines_without_dates():
    svc = [{"code": "X_TURN", "name": "Turnaround handling", "unit": "", "rate": "100", "currency": "USD"}]
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["Invoice No:", "77"])
    ws.append(["Description", "Qty", "Rate", "Amount"])
    ws.append(["TURNAROUND HANDLING", 3, 100, 300])
    ws.append(["VAT 15%", None, None, 45])
    ws.append(["Total", None, None, 345])
    buf = io.BytesIO()
    wb.save(buf)
    r = si.read(buf.getvalue(), svc, date(2026, 12, 1), date(2026, 12, 15))
    assert r["invoice_no"] == "77" and len(r["flights"]) == 1 and r["flights"][0]["flight_in"] == "ALL"
    assert r["flights"][0]["items"] == [{"description": "Turnaround handling", "qty": "3", "rate": "100.00", "amount": "300.00", "remark": ""}]
    assert r["grand_total"]["total"] == "300.00"
