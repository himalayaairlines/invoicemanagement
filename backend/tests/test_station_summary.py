"""Station summary: the flight log laid out like dnata's invoice (Dubai), reconciled with the invoice uploaded."""
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.models import FlightLog, FlightService, SummaryUpload
from app.services import station_summary as ss

DATA = Path(__file__).parent / "data"
FILE = DATA / "dnata_dxb_nov2026.pdf"


def test_reading_dnatas_invoice():
    r = ss.read_dnata(FILE.read_bytes())
    assert (r["invoice_no"], r["period_from"], r["period_to"]) == ("DXBPHI2026110094", "2026-11-01", "2026-11-30")
    assert r["grand_total"]["total"] == "450915.68" and r["warnings"] == []
    assert len(r["flights"]) == 42 and sum(len(f["items"]) for f in r["flights"]) == 244
    assert sum(Decimal(f["total"]) for f in r["flights"]) == Decimal("450915.68")
    turn = [s for s in r["summary"] if s["description"] == "Turnaround handling"]
    assert [(s["qty"], s["type"], s["rate"]) for s in turn] == [("1", "A319", "7646.00"), ("41", "A320", "8163.00")]
    second = r["flights"][1]
    assert (second["flight_in"], second["flight_out"], second["sta"], second["ata"]) == ("H9765", "H9766", "2026-11-02T02:00", "2026-11-02T03:18")
    acu = second["items"][0]
    assert (acu["description"], acu["unit"], acu["qty"]) == ("ACU Mobile", "Per half hour", "4")
    assert second["items"][3]["remark"] == "seq.83/2 pc off due n/s"


def test_summary_against_the_flight_log(world, db, monkeypatch):
    from app.agreements import dnata_dxb
    station = world.new_station("Asia/Dubai")
    monkeypatch.setitem(ss.FORMATS, (station.code, "GROUND_HANDLING"), ss.FORMATS[("DXB", "GROUND_HANDLING")])
    try:
        contract = dnata_dxb.load(db, station, world.admin)[0]
        db.flush()
        v = contract.vendor_id

        def log(day, flight, movement, services):
            fl = FlightLog(station_id=station.id, operating_date=day, flight_number=flight, movement=movement, aircraft_reg="9N-ALM",
                           aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False,
                           route_from="KTM" if movement == "ARR" else station.code, route_to=station.code if movement == "ARR" else "KTM")
            fl.services = [FlightService(service_code=c, vendor_id=v, quantity=Decimal(q), not_used=False, note="") for c, q in services]
            db.add(fl)

        # 1 Nov as invoiced, except one crew bus less; 2 Nov: only the arrival logged, with the turnaround; 3 Nov not logged.
        log(date(2026, 11, 1), "H9765", "ARR", [("DN_ACU_NB", "2"), ("DN_CREW_BUS", "1"), ("DN_BRS", "321")])
        log(date(2026, 11, 1), "H9766", "DEP", [("DN_TURN_A320", "1"), ("DN_GROUNDED", "1"), ("DN_FIXED_GPU_SUPPORT", "1")])
        log(date(2026, 11, 2), "H9765", "ARR", [("DN_TURN_A320", "1")])
        r = ss.read_dnata(FILE.read_bytes())
        warnings = r.pop("warnings")
        db.add(SummaryUpload(station_id=station.id, kind="GROUND_HANDLING", invoice_no=r["invoice_no"], period_from=date(2026, 11, 1),
                             period_to=date(2026, 11, 30), data=r, warnings=warnings, file_name="dnata.pdf", uploaded_by=world.admin.id))
        db.flush()
        out = ss.build(db, station, "GROUND_HANDLING", date(2026, 11, 1), date(2026, 11, 3))
        lines = {(l["description"], l["type"]): l for l in out["lines"]}
        assert out["turnarounds_on_invoice"] == 3 and out["flights_in_log"] == 3
        turn = lines[("Turnaround handling", "A320")]
        assert (turn["system"]["qty"], turn["uploaded"]["qty"], turn["difference"]["qty"]) == ("2", "3", "1")
        assert turn["flag"] and "not in the flight log: 03 Nov H9765/H9766" in turn["reason"]
        crew = lines[("Additional Crew Transport", "")]
        assert crew["difference"] == {"qty": "5", "amount": "2145.00"}
        assert "01 Nov H9765/H9766: invoice 2, flight log 1" in crew["reason"]
        econ = lines[("Economic Surcharge", "A320")]
        assert econ["system"] is None and "4% of the turnaround" in econ["reason"]
        brs = lines[("Baggage Reconciliation System charges", "")]
        assert brs["difference"]["qty"] == "630"                 # 322 + 308 on 2 and 3 Nov
        gpu = lines[("GPU connection - Aerobridge / Pit", "")]
        assert gpu["flag"] and "02 Nov H9765/H9766: invoice 1, flight log 0" in gpu["reason"], gpu["reason"]
        first = next(p for p in out["pairs"] if p["date"] == "2026-11-01")
        assert first["in_log"] == ["H9765 KTM-" + station.code, "H9766 " + station.code + "-KTM"] and first["on_invoice"]
        assert ss.xlsx(out)[:2] == b"PK"
    finally:
        db.rollback()


def test_admin_only_upload_and_note(world, db, monkeypatch):
    station = world.new_station("Asia/Dubai")
    db.commit()
    monkeypatch.setitem(ss.FORMATS, (station.code, "GROUND_HANDLING"), ss.FORMATS[("DXB", "GROUND_HANDLING")])
    q = "?kind=GROUND_HANDLING&date_from=2026-11-01&date_to=2026-11-15"
    url = f"/api/stations/{station.id}/summary"
    agent = world.user("STATION_MANAGER", stations=[station])
    db.commit()
    assert world.client(agent).get(url + q).status_code == 403
    c = world.client(world.admin)
    up = c.post(url + "/upload" + q, files={"file": ("dnata.pdf", FILE.read_bytes(), "application/pdf")})
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["uploaded"]["flights"] == 42 and body["covered"] == {"from": "2026-11-01", "to": "2026-11-30"}
    assert body["turnarounds_on_invoice"] == 15              # 1 to 15 Nov only
    line = next(l for l in body["lines"] if l["flag"])
    noted = c.put(url + "/note", json={"kind": "GROUND_HANDLING", "line_key": line["key"], "date_from": "2026-11-01",
                                       "date_to": "2026-11-15", "text": "Flights not entered yet"}).json()
    assert next(l for l in noted["lines"] if l["key"] == line["key"])["explanation"] == "Flights not entered yet"
    again = c.post(url + "/upload" + q, files={"file": ("dnata.pdf", FILE.read_bytes(), "application/pdf")}).json()
    assert again["uploaded"]["replaced"] and len(again["uploads"]) == 1
    assert c.get(url + "/summary.xlsx" + q).content[:2] == b"PK"
    # Verification: Verified and the remarks are kept with their names.
    rv = url + f"/upload/{again['uploads'][0]['id']}/review" + q
    # Remarks are optional
    assert c.put(rv, json={"remarks": "", "verified": True}).json()["uploads"][0]["verified"]
    c.put(rv, json={"remarks": "", "verified": False})
    done = c.put(rv, json={"remarks": "Waiting for email confirmation", "verified": True}).json()["uploads"][0]
    assert done["verified"] and done["remarks"] == "Waiting for email confirmation" and done["verified_by"] and done["remarks_by"]
    assert world.client(agent).put(rv, json={"remarks": "x", "verified": True}).status_code == 403
    undone = c.put(rv, json={"remarks": "Waiting for email confirmation", "verified": False}).json()["uploads"][0]
    assert not undone["verified"] and undone["verified_at"] is None and undone["remarks"] == "Waiting for email confirmation"
    # A verified invoice cannot be removed or uploaded again until Verified is undone.
    c.put(rv, json={"remarks": "Discrepancy raised with dnata", "verified": True})
    assert c.delete(url + f"/upload/{again['uploads'][0]['id']}" + q).status_code == 409
    assert c.post(url + "/upload" + q, files={"file": ("dnata.pdf", FILE.read_bytes(), "application/pdf")}).status_code == 409
    # The register of verified invoices, all stations: its history from the audit trail.
    reg = c.get(f"/api/verified-invoices?station_id={station.id}").json()
    row = reg["rows"][0]
    assert row["verified"] and row["remarks"] == "Discrepancy raised with dnata" and row["station"]["code"] == station.code
    events = [e["event"] for e in row["history"]]
    assert events[0] == "Uploaded" and events.count("Verified") == 3 and "Verified undone" in events
    assert any("line(s) differed" in e["detail"] for e in row["history"] if e["event"] == "Verified")
    assert c.get(f"/api/verified-invoices?station_id={station.id}&status=not_verified").json()["rows"] == []
    assert c.get(f"/api/verified-invoices?station_id={station.id}&month_from=2026-12").json()["rows"] == []
    assert len(c.get(f"/api/verified-invoices?station_id={station.id}&month_from=2026-11&month_to=2026-11&kind=GROUND_HANDLING").json()["rows"]) == 1
    assert c.get(f"/api/verified-invoices/register.xlsx?station_id={station.id}").content[:2] == b"PK"
    assert world.client(agent).get("/api/verified-invoices").status_code == 403
    c.put(rv, json={"remarks": "Discrepancy raised with dnata", "verified": False})
    bad = c.post(url + "/upload" + q, files={"file": ("x.pdf", (DATA / "caab_p7p8_sep2026.pdf").read_bytes(), "application/pdf")})
    assert bad.status_code == 422
    assert c.delete(url + f"/upload/{again['uploads'][0]['id']}" + q).json()["uploads"] == []


def test_biman_forms_checked_one_by_one(world, db, monkeypatch, tmp_path):
    """Dhaka: Biman's handwritten forms are shown page by page, filled in from the flight log, and counted once checked."""
    import json

    from app.agreements import biman_dac
    from app.models import Contract, RateVersion
    from app.config import get_settings
    from app.storage import FilesystemStorage
    monkeypatch.setattr("app.storage._storage", FilesystemStorage(str(tmp_path)))
    monkeypatch.setattr(get_settings(), "max_upload_mb", 10)
    station = world.new_station("Asia/Dhaka")
    monkeypatch.setitem(ss.FORMATS, (station.code, "GROUND_HANDLING"), ss.FORMATS[("DAC", "GROUND_HANDLING")])
    contract = biman_dac.load(db, station, world.admin)[0]
    db.commit()
    try:
        v = contract.vendor_id
        for d, pax in ((2, 170), (4, 111)):
            fl = FlightLog(station_id=station.id, operating_date=date(2026, 10, d), flight_number="H9679", movement="DEP", aircraft_reg="9N-ALW",
                           aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False,
                           route_from=station.code, route_to="KTM")
            fl.services = [FlightService(service_code=c, vendor_id=v, quantity=Decimal(q), not_used=False, note="")
                           for c, q in (("BG_TURN", 1), ("BG_DCS", pax), ("BG_HEADSET", 1), ("BG_BOARDING_PASS", pax), ("BG_BAG_TAG", 100))]
            db.add(fl)
        db.commit()
        c = world.client(world.admin)
        url = f"/api/stations/{station.id}/summary"
        q = "?kind=GROUND_HANDLING&date_from=2026-10-01&date_to=2026-10-31"
        up = c.post(url + "/upload" + q, files={"file": ("forms.pdf", (DATA / "biman_forms_oct2026.pdf").read_bytes(), "application/pdf")})
        assert up.status_code == 200, up.text
        body = up.json()
        assert body["forms_to_confirm"] == 17 and body["turnarounds_on_invoice"] == 0
        assert "17 form(s) uploaded and 2" in body["uploads"][0]["warnings"][0]
        uid = body["uploads"][0]["id"]
        forms = c.get(url + f"/upload/{uid}").json()["forms"]
        assert forms[0]["std"].startswith("2026-10-02") and {i["description"] for i in forms[0]["items"]} >= {"DCS", "Head set"}
        assert c.get(url + f"/upload/{uid}/page/1.jpg").content[:2] == b"\xff\xd8"
        # Form 1 as written: head set 136, B/TAG 118.
        meta = json.loads((Path("app/data/biman_dac_forms_oct2026.json")).read_text())["forms"][0]
        saved = c.put(url + f"/upload/{uid}/form/1" + q, json={"date": meta["date"], "flight": "H9 679", "serial": meta["serial"],
                                                                "reg": meta["reg"], "form_total": meta["form_total"], "remark": "",
                                                                "items": meta["items"]})
        assert saved.status_code == 200, saved.text
        out = saved.json()
        assert out["forms_to_confirm"] == 16 and out["turnarounds_on_invoice"] == 1
        lines = {l["description"]: l for l in out["lines"]}
        head = lines["Head set"]
        assert head["uploaded"]["amount"] == "136.00" and "Rate: invoice 136.00, agreement 46.00" in head["reason"]
        tag = lines["B/TAG (baggage tag)"]
        assert "02 Oct H9679: invoice 118, flight log 100" in tag["reason"]
        assert not lines["DCS"]["flag"] or "04 Oct" in lines["DCS"]["reason"]
        assert out["warnings"] == []
    finally:
        db.rollback()


def test_reading_matar_and_qas():
    m = ss.read_matar((DATA / "matar_doh_oct2026.pdf").read_bytes())
    assert (m["invoice_no"], m["period_from"], m["period_to"], len(m["flights"])) == ("33234", "2026-10-16", "2026-10-31", 11)
    assert m["grand_total"]["total"] == "247681.00" and m["warnings"] == []
    adf = next(i for i in m["flights"][1]["items"] if i["description"] == "Airport Development Fees")
    assert (adf["qty"], adf["rate"], adf["amount"]) == ("149", "60.00", "8940.00")
    assert m["flights"][-1]["reg"] == "9NALM"                      # "02:29NALM" on the statement
    q = ss.read_qas((DATA / "qas_doh_oct2026.pdf").read_bytes())
    assert (q["invoice_no"], q["period_from"], q["period_to"], len(q["flights"])) == ("ICN005360", "2026-10-01", "2026-10-30", 28)
    assert q["grand_total"]["total"] == "452053.20" and q["warnings"] == [] and len(q["summary"]) == 13
    f = q["flights"][1]
    assert (f["flight_in"], f["flight_out"], f["type"], f["sta"], f["std"]) == ("H9364", "H9363", "A320", "2026-10-02T00:46", "2026-10-02T01:58")


def test_doha_summaries_against_the_flight_log(world, db, monkeypatch):
    from app.agreements import matar_doh, qas_doh
    station = world.new_station("Asia/Qatar")
    for k in ("AIRPORT", "GROUND_HANDLING"):
        monkeypatch.setitem(ss.FORMATS, (station.code, k), ss.FORMATS[("DOH", k)])
    try:
        matar = matar_doh.load(db, station, world.admin)[0]
        qas = qas_doh.load(db, station, world.admin)[0]
        db.flush()

        def log(day, flight, movement, services):
            fl = FlightLog(station_id=station.id, operating_date=day, flight_number=flight, movement=movement, aircraft_reg="9N-ALM",
                           aircraft_type="A320", flight_type="SCHEDULE", one_leg_load=False, atb="", promo_period=False,
                           route_from="KTM" if movement == "ARR" else station.code, route_to=station.code if movement == "ARR" else "KTM")
            fl.services = [FlightService(service_code=c, vendor_id=v.vendor_id, quantity=Decimal(q), not_used=False, note="")
                           for c, v, q in services]
            db.add(fl)

        log(date(2026, 10, 17), "H9354", "ARR", [("MATAR_LANDING_A320", matar, "1"), ("TURN_A320", qas, "1")])
        log(date(2026, 10, 17), "H9353", "DEP", [("MATAR_ADF_DEP", matar, "149"), ("MATAR_PFC_DEP", matar, "149"),
                                                 ("MATAR_PSSF_DEP", matar, "149"), ("MATAR_PLB_NB", matar, "1"),
                                                 ("WASTE_NB", qas, "1"), ("LAVATORY", qas, "1"), ("DCS", qas, "149")])
        for kind, name in (("AIRPORT", "matar_doh_oct2026.pdf"), ("GROUND_HANDLING", "qas_doh_oct2026.pdf")):
            r = (ss.read_matar if kind == "AIRPORT" else ss.read_qas)((DATA / name).read_bytes())
            w = r.pop("warnings")
            db.add(SummaryUpload(station_id=station.id, kind=kind, invoice_no=r["invoice_no"], period_from=date.fromisoformat(r["period_from"]),
                                 period_to=date.fromisoformat(r["period_to"]), data=r, warnings=w, file_name=name, uploaded_by=world.admin.id))
        db.flush()
        air = ss.build(db, station, "AIRPORT", date(2026, 10, 17), date(2026, 10, 17))
        lines = {l["description"]: l for l in air["lines"]}
        # The arrival H9354 on the statement takes the departure H9353's charges too: one turnaround.
        assert [sorted(p["in_log"]) for p in air["pairs"]] == [["H9353 " + station.code + "-KTM", "H9354 KTM-" + station.code]]
        assert lines["Airport Development Fees"]["system"]["qty"] == "149" and not lines["Airport Development Fees"]["flag"]
        assert lines["GPU Usage Charge"]["flag"] and "Not entered in the flight log: 17 Oct H9354" in lines["GPU Usage Charge"]["reason"]
        gh = ss.build(db, station, "GROUND_HANDLING", date(2026, 10, 1), date(2026, 10, 31))
        lines = {l["description"]: l for l in gh["lines"]}
        assert gh["turnarounds_on_invoice"] == 28
        dcs = lines["D.C.S. (Handling Company)"]
        assert dcs["uploaded"]["qty"] == "4093" and "bills the whole month's D.C.S." in dcs["reason"]
        assert "not in the flight log" in lines["Basic handling turnaround"]["reason"]
    finally:
        db.rollback()


def test_dubai_airports_invoice_and_matar_second_half():
    r = ss.read_dxb_airport((DATA / "dxb_airport_1-14nov2026.pdf").read_bytes())
    assert (r["period_from"], r["period_to"], len(r["flights"]), r["grand_total"]["total"]) == ("2026-11-01", "2026-11-14", 15, "366442.45")
    assert r["warnings"] == []          # every tax invoice line equals its detail report
    assert [i["no"] for i in r["invoices"]] == ["2636711", "2636772", "2636493", "2636643", "2636833"]
    first = r["flights"][0]             # H9 765 arrives 31 Oct 21:21, H9 766 departs 1 Nov 00:49: one turnaround, on 1 Nov
    assert (first["flight_in"], first["ata"], first["flight_out"], first["atd"], first["sta"]) == ("H9765", "2026-10-31T21:21", "H9766", "2026-11-01T00:49", None)
    items = {i["description"]: (i["qty"], i["amount"]) for i in first["items"]}
    assert items["Passenger Service Charges"] == ("164", "7380.00") and items["PSCDCAA"] == ("164", "2460.00")
    assert items["Aircraft Landing Fee"] == ("1", "1554.63") and items["Aircraft Parking Fee"] == ("1", "761.00")
    m = ss.read_matar((DATA / "matar_16-30nov2026.pdf").read_bytes())
    assert (m["invoice_no"], m["invoice_date"], m["period_from"], m["period_to"], len(m["flights"]), m["grand_total"]["total"]) == \
        ("33516", "02-DEC-26", "2026-11-16", "2026-11-30", 20, "365280.00")
    assert m["flights"][15]["transfer"] == 2 and m["flights"][0]["service"] == "J"
    # Two departures of H9 766 on 2 Nov (02:32 and 23:37) stay two turnarounds.
    keys = [ss._block_key(f) for f in r["flights"]]
    assert len(set(keys)) == 15 and "2026-11-02|H9765/H9766|02:32" in keys and "2026-11-02|H9765/H9766|23:37" in keys
    p = ss.read_pos((DATA / "pos_kul_oct2026.pdf").read_bytes())
    assert (p["invoice_no"], p["period_from"], p["period_to"], p["grand_total"]["total"], p["warnings"]) == \
        ("180000779226/180000765126", "2026-10-01", "2026-10-31", "46050.40", [])
    assert sum(1 for f in p["flights"] if any(i["description"] == "Basic handling charge" for i in f["items"])) == 19
    assert len({ss._block_key(f) for f in p["flights"]}) == len(p["flights"]) == 20     # two on 28 Oct, a cargo-only flight on 27 Oct
    f26 = next(f for f in p["flights"] if f["sta"].startswith("2026-10-26"))
    assert {i["description"]: (i["qty"], i["amount"]) for i in f26["items"]} == {"Basic handling charge": ("1", "2350.00"),
                                                                                  "Cargo handling weight": ("1400", "168.00")}


def test_biman_typed_bill():
    r = ss.read_biman_bill((DATA / "biman_bill_oct2026.pdf").read_bytes())
    assert (r["invoice_no"], r["period_from"], r["period_to"], len(r["flights"]), r["grand_total"]["total"], r["warnings"]) == \
        ("DACKUBG/021/11/2026/H9/260", "2026-10-01", "2026-10-31", 17, "44820.97", [])
    f = r["flights"][2]                 # 5 Oct, form 129553: basic, DCS 123 pax, head set, pax step, ramp coach, B/PASS, B/TAG
    assert (f["flight_out"], f["std"], f["serial"], f["reg"], f["pax_out"]) == ("H9679", "2026-10-05", "129553", "9NALW", 123)
    assert {i["description"]: i["amount"] for i in f["items"]} == {
        "Basic Ground Handling Charge": "2200.00", "DCS": "98.40", "Head set": "136.00", "Pax step": "90.00", "Ramp coach": "150.00",
        "B/PASS (boarding pass)": "9.20", "B/TAG (baggage tag)": "7.38"}
    with pytest.raises(ss.ReadError):
        ss.read_biman_bill((DATA / "matar_16-30nov2026.pdf").read_bytes())


def test_klia_invoice_listing(world, db, monkeypatch):
    from app.agreements import klia_kul
    from tests.test_charge_note import _unload
    _unload(db, klia_kul.CONTRACT_REF)
    station = world.new_station("Asia/Kuala_Lumpur")
    klia_kul.load(db, station, world.admin)
    agent = world.user("STATION_AGENT", stations=[station])
    db.commit()
    monkeypatch.setitem(ss.FORMATS, (station.code, "AIRPORT"), ss.FORMATS[("KUL", "AIRPORT")])
    # 2-6 Nov: five departures with landing, aerobridge, check-in counter; PSC, additional PSC and PSSC for 803 passengers.
    pax = [161, 160, 160, 161, 161]
    for i, p in enumerate(pax):
        row = world.row("H9891", services={"KLIA_LANDING_A320": "1", "KLIA_PBB": "1", "KLIA_CIC": "1", "KLIA_PSC": str(p),
                                            "KLIA_PSC_ADDL": str(p), "KLIA_PSSC": str(p)})
        assert world.save([row], station=station, day=date(2026, 11, 2 + i), user=agent).status_code == 200
    c = world.client(world.admin)
    url = f"/api/stations/{station.id}/summary"
    q = "?kind=AIRPORT&date_from=2026-11-01&date_to=2026-11-30"
    up = c.post(url + "/upload" + q, files={"file": ("klia.xlsx", (DATA / "klia_listing_nov2026.xlsx").read_bytes(), "application/octet-stream")})
    assert up.status_code == 200, up.text
    d = up.json()
    assert d["layout"] == "klia" and d["uploaded"]["period_from"] == "2026-10-22" and d["uploaded"]["period_to"] == "2026-11-20"
    rows = {(r["charge"], r["from"]): r for r in d["listing"]}
    land = rows[("LANDING", "2026-11-02")]
    assert (land["system_qty"], land["system_amount"], land["amount"], land["flag"]) == ("5", "4733.05", "4733.05", False)
    psc = rows[("PSC", "2026-11-02")]
    assert (psc["system_qty"], psc["system_amount"], psc["flag"]) == ("803", "53801.00", False)
    assert rows[("PSSC", "2026-11-02")]["system_amount"] == "4818.00" and not rows[("PSSC", "2026-11-02")]["flag"]
    assert rows[("LANDING", "2026-11-10")]["flag"] and rows[("LANDING", "2026-11-10")]["system_amount"] == "0.00"   # no flights logged
    assert len(land["flights"]) == 5
    _unload(db, klia_kul.CONTRACT_REF)
