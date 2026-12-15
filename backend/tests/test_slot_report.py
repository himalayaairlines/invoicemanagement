"""FOCS Main calculation: the slot report read, worked out and written as the dispatch team's workbook does."""
from datetime import datetime, time, timedelta
from pathlib import Path

from openpyxl import load_workbook

from app.services import slot_report as sr

DATA = Path(__file__).parent / "data"
FILE = DATA / "GROUND_TIME_SLOT_OCT_2026.xlsx"


def _minutes(v):
    if v is None:
        return None
    if isinstance(v, timedelta):
        return round(v.total_seconds() / 60)
    if isinstance(v, time):
        return v.hour * 60 + v.minute
    if isinstance(v, datetime):
        return round((v - datetime(1899, 12, 30)).total_seconds() / 60) % 1440
    return round(float(v) * 1440)


def test_reads_and_works_out_like_the_workbook():
    rows, warnings = sr.parse(FILE.read_bytes())
    assert len(rows) == 281 and warnings == []
    assert rows[8] == {"date": "2026-10-01", "flight": "HIM765", "from": "KTM", "to": "DXB", "std": "17:30", "sta": "22:15", "resched": "",
                       "reg": "9N-ALW", "dc": "17:29", "out": "18:00", "off": "18:06", "on": "22:21", "in": "22:29", "note": ""}
    assert rows[9]["out"] == "00:33"                 # typed as 1 Jan 1900 00:33 in the workbook
    assert rows[30]["note"] == "Return To Base" and rows[23]["resched"] == "11:20"
    got = sr.compute(rows)
    excel = load_workbook(FILE, data_only=True).active
    formulas = load_workbook(FILE).active
    checked = 0
    for i, c in enumerate(got):
        n = i + 2
        f = formulas[f"N{n}"].value
        if isinstance(f, str) and f.startswith("="):
            assert c["ground_time"] == _minutes(excel[f"N{n}"].value), (n, c)
            checked += 1
        late, before = _minutes(excel[f"P{n}"].value), _minutes(excel[f"O{n}"].value)
        if formulas[f"P{n}"].value and not formulas[f"O{n}"].value:
            assert (c["late"] or 0) == late, (n, c)
        if formulas[f"O{n}"].value and not formulas[f"P{n}"].value:
            assert (c["arr_before"] or 0) == before, (n, c)
    assert checked == 139


def test_written_back_in_the_same_format(tmp_path):
    import subprocess
    rows, _ = sr.parse(FILE.read_bytes())
    out = tmp_path / "slot.xlsx"
    out.write_bytes(sr.build(rows))
    ws = load_workbook(out).active
    assert [c.value for c in ws[1]][:16] == [c.value for c in load_workbook(FILE).active[1]][:16]
    assert ws["N10"].value == "=J11-M10" and ws["P10"].value == "=M10-F10" and ws["J11"].value == datetime(1900, 1, 1, 0, 33)
    assert ws["N32"].value == "Return To Base" and "N32:P32" in [str(m) for m in ws.merged_cells.ranges]
    assert ws["G25"].font.color.rgb == "FFFF0000" and str(ws.data_validations.dataValidation[0].sqref) == "H2:H282"
    # Recalculated by LibreOffice, the formulas give the same as the workbook.
    subprocess.run(["soffice", "--headless", "--convert-to", "xlsx", "--outdir", str(tmp_path / "calc"), str(out)],
                   check=True, capture_output=True, timeout=120)
    calc = load_workbook(tmp_path / "calc" / "slot.xlsx", data_only=True).active
    excel = load_workbook(FILE, data_only=True).active
    worked = sr.compute(rows)
    for i, c in enumerate(worked):
        n = i + 2
        if c["ground_time"] is not None:
            assert _minutes(calc[f"N{n}"].value) == c["ground_time"], n
        if c["late"] is not None:
            assert _minutes(calc[f"P{n}"].value) == c["late"], n
        if c["arr_before"] is not None:
            assert _minutes(calc[f"O{n}"].value) == c["arr_before"], n
    assert _minutes(calc["N10"].value) == _minutes(excel["N10"].value) == 124


def test_dubai_turnarounds(world, db):
    rows, _ = sr.parse(FILE.read_bytes())
    turns = sr.dubai(db, rows)["turns"]
    first = turns[0]
    # 1 Oct: STA 22:15, on block 22:29 (14 min late: no surcharge); scheduled ground 1:00 (STD 23:15), actual 2:04.
    assert (first["arr_flight"], first["late_min"], first["late_band"], first["scheduled_gt"], first["actual_gt"],
            first["extended"], first["grounded_hours"], first["local_date"]) == ("HIM765", 14, None, 60, 124, 64, 1, "2026-10-02")
    assert all(t["grounded_hours"] <= 3 for t in turns)
    assert sr.late_band(60) == ("DN_LATE_60", 30) and sr.late_band(15) == (None, 0) and sr.late_band(241)[1] == 50


def test_dubai_checked_against_the_flight_log(world, db):
    from datetime import date
    from decimal import Decimal

    from app.agreements import dnata_dxb
    from app.models import FlightLog, FlightService
    rows, _ = sr.parse(FILE.read_bytes())
    station = world.new_station("Asia/Dubai")
    try:
        contract = dnata_dxb.load(db, station, world.admin)[0]
        v = contract.vendor_id

        def log(day, number, movement, services):
            lg = FlightLog(station_id=station.id, operating_date=day, flight_number=number, movement=movement, aircraft_reg="9N-ALW",
                           aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False)
            lg.services = [FlightService(service_code=c, vendor_id=v, quantity=Decimal(q), not_used=False, note="") for c, q in services]
            db.add(lg)

        # 2 Oct (Dubai time): HIM765/766 of 1 Oct UTC: 14 min late (nothing), grounded 1:04 longer than the 1:00 scheduled: 1 hour.
        log(date(2026, 10, 2), "H9765", "ARR", [("DN_TURN_A320", "1")])
        log(date(2026, 10, 2), "H9766", "DEP", [("DN_GROUNDED", "1")])
        # 3 Oct: HIM765 of 2 Oct, on block 22:33 (18 min late: 10%), out 06:39 next leg... logged as 30% and no hours.
        log(date(2026, 10, 3), "H9765", "ARR", [("DN_TURN_A320", "1"), ("DN_LATE_60", "1")])
        db.flush()
        got = sr.dubai(db, rows, station=station)
        t1, t2 = got["turns"][0], got["turns"][1]
        assert t1["in_flight_log"] and t1["problems"] == [] and t1["logged_hours"] == 1
        assert t1["turn_rate"] == "8163.00" and t1["expected_amount"] == "1224.45"     # 15% x 8,163 x 1 hour
        assert t2["late_min"] == 18 and t2["late_band"] == "DN_LATE_16" and t2["logged_band"] == "DN_LATE_60"
        assert any("expected 10% (16-59 min), logged 30% (60-120 min)" in p for p in t2["problems"])
        assert all(t["problems"][-1] == "not in the DXB flight log" for t in got["turns"][2:] if not t["in_flight_log"])
        odd = next(t for t in got["turns"] if t["date"] == "2026-10-27")
        assert odd["problems"][0].startswith("scheduled ground time 0:00 (STA 23:00, STD 23:00)")
    finally:
        db.rollback()


def test_month_import_and_export(world, db):
    dispatch, agent = world.user("FLIGHT_DISPATCH"), world.user("STATION_AGENT")
    db.commit()
    c = world.client(dispatch)
    up = c.post("/api/focs/slot/2026-10/import", files={"file": ("slot.xlsx", FILE.read_bytes(), "application/octet-stream")})
    assert up.status_code == 200, up.text
    body = up.json()
    assert len(body["rows"]) == 281 and body["rows"][8]["ground_time"] == 124 and body["dubai"]["turns"]
    assert c.post("/api/focs/slot/2026-09/import", files={"file": ("slot.xlsx", FILE.read_bytes(), "application/octet-stream")}).status_code == 422
    x = c.get("/api/focs/slot/2026-10/excel")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    assert world.client(agent).get("/api/focs/slot/2026-10").status_code == 403
    assert c.delete("/api/focs/slot/2026-10").status_code == 200
    assert c.get("/api/focs/slot/2026-10").json()["rows"] == []
