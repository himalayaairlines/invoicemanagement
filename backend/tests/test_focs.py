"""FOCS: the flight dispatch day-to-day record works out exactly what the station's own workbook works out, and the
download is that workbook with the day's values in it."""
from datetime import date, timedelta
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import delete

from app.models import FocsDay
from app.services import focs

TEMPLATE = Path(focs.TEMPLATE)


def _minutes(v):
    if v is None:
        return None
    if isinstance(v, timedelta):
        return round(v.total_seconds() / 60)
    if hasattr(v, "hour"):
        return v.hour * 60 + v.minute
    return round(v * 1440)


def test_formulas_match_the_values_excel_worked_out():
    _, record = focs.parse(TEMPLATE.read_bytes())
    got = focs.compute(record)
    ws = load_workbook(TEMPLATE, data_only=True).worksheets[0]
    for i, r in enumerate(range(focs.FIRST_ROW, focs.LAST_ROW + 1)):
        row = got["rows"][i]
        assert row["air"] == _minutes(ws[f"N{r}"].value), r
        assert row["block"] == _minutes(ws[f"O{r}"].value), r
        assert row["seats"] == ws[f"P{r}"].value, r
        assert row["eta"] == _minutes(ws[f"T{r}"].value) % 1440, r
        assert row["metar_check"] == _minutes(ws[f"U{r}"].value) % 1440, r
        assert row["delay"] == _minutes(ws[f"X{r}"].value), r
        assert (row["delayed"] if row["delayed"] != "" else None) == ws[f"Y{r}"].value, r
    t, ops = got["totals"], got["operational"]
    assert (t["sectors"], t["air"], t["block"], t["seats"], t["pax"], t["delayed"]) == (
        ws["C45"].value, _minutes(ws["N45"].value), _minutes(ws["O45"].value), ws["P45"].value, ws["Q45"].value, ws["Y45"].value)
    assert [ops[k] for k in ("scheduled", "operated", "normal", "abnormal", "cancelled", "delayed", "on_time", "load_factor")] == \
        [ws[f"H{r}"].value for r in range(57, 65)]
    assert ops["utilisation"] == _minutes(ws["H65"].value)
    assert abs(ops["per_aircraft"] - ws["H66"].value.total_seconds() / 60) < 1e-6
    assert (ops["a319"], ops["a320"]) == (_minutes(ws["H68"].value), _minutes(ws["H69"].value))
    excel_codes = {str(ws.cell(28, c).value): ws.cell(45, c).value for c in range(28, 102) if ws.cell(45, c).value}
    assert got["delay_codes"] == excel_codes == {"62": 1, "81": 6, "87": 1, "89": 1, "93": 2, "99": 1}


def test_cancelled_and_midnight():
    record = focs.default_record()
    f = record["flights"]
    f[0].update({"from": "KTM", "to": "DXB", "std": "23:50", "out": "00:20", "reg": "9N-ALW", "pax": 100})
    f[1].update({"from": "DXB", "to": "KTM", "std": "00:10", "out": "23:55", "reg": "9N-AJK", "delay_details": "xxd"})
    got = focs.compute(record)
    assert got["rows"][0]["delay"] == 30 and got["rows"][0]["delayed"] == 1
    assert got["rows"][1]["delay"] == -15 and got["rows"][1]["delayed"] == 0
    ops = got["operational"]
    assert (ops["scheduled"], ops["cancelled"], ops["operated"], ops["delayed"], ops["normal"]) == (2, 1, 1, 1, 0)
    assert ops["on_time"] == 0 and abs(ops["load_factor"] - 100 / 324) < 1e-9


def test_download_is_the_workbook_with_the_day_in_it():
    day, record = focs.parse(TEMPLATE.read_bytes())
    record["flights"][0]["remarks"] = "OFP changed: weather"
    record["flights"][0]["rnp"] = True
    built = focs.build(date(2026, 12, 8), record)
    original = load_workbook(TEMPLATE).worksheets[0]
    ws = load_workbook(__import__("io").BytesIO(built)).worksheets[0]
    formulas = lambda s: {c.coordinate: c.value for r in s.iter_rows() for c in r if isinstance(c.value, str) and c.value.startswith("=")}  # noqa: E731
    assert formulas(ws) == formulas(original) and len(formulas(ws)) == 1388
    assert {str(r) for r in ws.merged_cells.ranges} == {str(r) for r in original.merged_cells.ranges}
    assert len(ws.data_validations.dataValidation) == len(original.data_validations.dataValidation)
    assert ws["C8"].value.date() == date(2026, 12, 8) and ws["CX29"].value == "OFP changed: weather" and ws["V29"].value == focs.TICK
    again_day, again = focs.parse(built)
    assert again_day == "2026-12-08" and again == record


def test_api_save_load_conflict_and_permission(world, db):
    db.execute(delete(FocsDay))
    db.commit()
    dispatcher, station_agent = world.user("FLIGHT_DISPATCH"), world.user("STATION_AGENT", stations=[world.station])
    db.commit()
    c = world.client(dispatcher)
    first = c.get("/api/focs/days/2026-12-07").json()
    assert first["saved"] is False and first["record"]["header"]["night_handover_by"] == "NEELAM/ ASHMINA"
    assert all(not f["from"] for f in first["record"]["flights"])

    up = c.post("/api/focs/parse", files={"file": ("IT.xlsx", TEMPLATE.read_bytes(), "application/octet-stream")})
    assert up.status_code == 200 and up.json()["day"] == "2026-12-07"
    assert up.json()["computed"]["operational"]["on_time"] == 0.5
    saved = c.put("/api/focs/days/2026-12-07", json={"record": up.json()["record"]})
    assert saved.status_code == 200 and saved.json()["saved"] and saved.json()["computed"]["totals"]["pax"] == 1362

    # The next day starts from this day's handover, without its flights.
    nxt = c.get("/api/focs/days/2026-12-08").json()
    assert nxt["saved"] is False and nxt["record"]["contacts"] == saved.json()["record"]["contacts"]
    assert all(not f["from"] for f in nxt["record"]["flights"])

    stale = c.put("/api/focs/days/2026-12-07", json={"record": up.json()["record"], "base_updated_at": "2020-01-01T00:00:00+00:00"})
    assert stale.status_code == 409

    xl = c.get("/api/focs/days/2026-12-07/excel")
    assert xl.status_code == 200 and focs.parse(xl.content)[1]["flights"][0]["flight_no"] == "HIM757"

    bad = c.post("/api/focs/parse", files={"file": ("other.xlsx", _other_workbook(), "application/octet-stream")})
    assert bad.status_code == 422 and "FOCS format" in bad.json()["detail"]

    assert world.client(station_agent).get("/api/focs/days/2026-12-07").status_code == 403
    assert [d["day"] for d in c.get("/api/focs/days").json()] == ["2026-12-07"]
    db.execute(delete(FocsDay))
    db.commit()


def _other_workbook() -> bytes:
    import io

    from openpyxl import Workbook
    wb, buf = Workbook(), io.BytesIO()
    wb.active["A1"] = "something else"
    wb.save(buf)
    return buf.getvalue()
