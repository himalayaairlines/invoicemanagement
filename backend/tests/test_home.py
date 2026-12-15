def test_home_shows_each_role_its_work(world):
    world.log_flights([world.row("H9100")])                       # verified
    world.log_flights([world.row("H9101")], verify=False)         # waiting for the manager
    world.log_flights([world.row("H9102")], submit=False)         # not sent

    staff = world.client(world.agent).get("/api/home").json()
    st = staff["flights"][0]
    assert st["station"]["code"] == world.station.code and "admin" not in staff
    assert st["waiting_for_manager"] == 1 and st["is_manager"] is False
    day = next(d for d in st["dates"] if d["date"] == str(world.today))
    assert (day["waiting"], day["not_sent"], day["returned"]) == (1, 1, 0)
    # world.today is yesterday in UTC; depending on the hour it can still be "today" at the station
    assert st["not_sent"] + st["today_not_sent"] >= 1

    manager = world.client(world.manager).get("/api/home").json()
    assert manager["flights"][0]["is_manager"] is True and manager["flights"][0]["waiting_for_manager"] == 1



def test_admin_can_load_the_qas_agreement_from_the_screen(world, db):
    from sqlalchemy import select
    from app.models import Contract, RateVersion
    a = world.client(world.admin)
    station = world.new_station("Asia/Qatar")
    db.commit()
    listed = a.get("/api/admin/agreements").json()
    qas = next(x for x in listed if x["key"] == "qas-doh")
    assert (qas["reference"], qas["services"], qas["rates"], qas["unclear"]) == ("QTR-CNT-2024-2130", 69, 198, 0)
    if qas["loaded_at_station"] is None:
        r = a.post("/api/admin/agreements/qas-doh/load", json={"station_id": str(station.id)})
        assert r.status_code == 201 and r.json() == {"contract_id": r.json()["contract_id"], "drafts": 198, "unclear": 0}
        assert a.post("/api/admin/agreements/qas-doh/load", json={"station_id": str(station.id)}).status_code == 409
        assert world.client(world.manager).post("/api/admin/agreements/qas-doh/load", json={"station_id": str(station.id)}).status_code == 403
        home = world.client(world.admin2).get("/api/home").json()["admin"]
        assert home["rates_you_can_approve"] >= 198         # entered by the other administrator
        contract = db.execute(select(Contract).where(Contract.reference == "QTR-CNT-2024-2130")).scalar_one()
        for r in db.execute(select(RateVersion).where(RateVersion.contract_id == contract.id)).scalars():
            db.delete(r)
        db.delete(contract)
        db.commit()
