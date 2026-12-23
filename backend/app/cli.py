"""Operational commands.

    python -m app.cli create-admin --email it.admin@airline.example --name "First Admin"
    python -m app.cli check-config
    python -m app.cli setup-ktm      (run after every migration; does nothing once KTM is set up)
"""
import argparse
import getpass
import os
import sys

from sqlalchemy import func, or_, select

from .config import get_settings
from .db import session_scope
from .deps import audit
from .models import User
from .security import hash_password, password_problem, temporary_password_problem


def create_admin(email: str | None, username: str | None, name: str, temporary: bool) -> None:
    if not email and not username:
        sys.exit("Give --email or --username (or both)")
    password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Password: ")
    if problem := (temporary_password_problem(password) if temporary else password_problem(password)):
        sys.exit(problem)
    with session_scope() as db:
        clash = db.execute(select(User).where(or_(User.email == (email or "").lower(),
                                                  func.lower(User.username) == (username or "").lower()))).first()
        if clash:
            sys.exit("A user with that email or username already exists")
        user = User(email=email.lower() if email else None, username=username, full_name=name, role="ADMIN",
                    all_stations=True, password_hash=hash_password(password), must_change_password=temporary)
        db.add(user)
        db.flush()
        audit(db, None, "user.bootstrap_admin", "user", user.id, email=user.email, username=user.username)
    print(f"Administrator {username or email} created." + (" The password must be changed at first sign-in." if temporary else ""))


def setup_ktm() -> None:
    """Make the real Kathmandu station ready to use, once: remove the demo data, create KTM (no flight
    times logged) and load the NAC services (main charge, cargo, the invoice's services and Appendix 1)
    as draft rates. Real station users who were on the demo KTM, or have no station, get KTM.
    Safe to run on every start: each step is skipped when it is already done. Never stops the start."""
    from sqlalchemy.exc import IntegrityError

    from .agreements import nac_sgha
    from .demo import DemoError, _pending_files, delete_files_after_commit, remove_demo
    from .models import Station, UserStation

    def say(msg: str) -> None:
        print(f"setup-ktm: {msg}", flush=True)

    with session_scope() as db:
        ktm = db.execute(select(Station).where(Station.code == "KTM")).scalar_one_or_none()
        if ktm is not None and not ktm.is_demo and "KTM" in nac_sgha.loaded_stations(db):
            if ktm.record_times:
                ktm.record_times = False
            missing = nac_sgha.missing_at(db, ktm)
            if missing:
                admin = db.execute(select(User).where(User.role == "ADMIN", User.is_demo.is_(False), User.active.is_(True))
                                   .order_by(User.created_at)).scalars().first()
                if admin is not None:
                    nac_sgha.load(db, ktm, admin, reload=True)
                    say(f"added {len(missing)} new NAC service(s) to KTM: {', '.join(missing)}")
            gone = nac_sgha.remove_dropped(db, ktm)
            if gone:
                say(f"taken off the KTM list: {', '.join(gone)}")
            nac_sgha.apply_order_and_names(db)
            say("already done")
            return
        admin = db.execute(select(User).where(User.role == "ADMIN", User.is_demo.is_(False), User.active.is_(True))
                           .order_by(User.created_at)).scalars().first()
        if admin is None:
            say("no real administrator yet; skipped until one exists")
            return
        # Real station users who used the demo KTM keep working at the real one.
        move = []
        if ktm is not None and ktm.is_demo:
            move = list(db.execute(select(UserStation.user_id).join(User, User.id == UserStation.user_id).where(
                UserStation.station_id == ktm.id, User.is_demo.is_(False))).scalars())
        demo_left = db.execute(select(Station.id).where(Station.is_demo.is_(True)).limit(1)).first() or \
            db.execute(select(User.id).where(User.is_demo.is_(True)).limit(1)).first()
        if demo_left:
            try:
                with db.begin_nested():
                    removed = remove_demo(db)
                audit(db, admin, "demo.removed", "system", "demo-data", via="setup-ktm", **removed)
                say(f"demo data removed: {removed}")
            except (DemoError, IntegrityError) as exc:
                _pending_files.clear()
                say(f"demo data NOT removed ({exc}); remove it under Administration, then start again")
                return
        ktm = db.execute(select(Station).where(Station.code == "KTM")).scalar_one_or_none()
        if ktm is None:
            ktm = Station(code="KTM", name="Kathmandu", timezone="Asia/Kathmandu", record_times=False)
            db.add(ktm)
            db.flush()
            audit(db, admin, "station.created", "station", ktm.id, ktm.id, code="KTM", via="setup-ktm")
            say("station KTM created")
        ktm.record_times = False
        if "KTM" not in nac_sgha.loaded_stations(db):
            contract, clear, unclear = nac_sgha.load(db, ktm, admin)
            audit(db, admin, "agreement.loaded", "contract", contract.id, ktm.id, agreement="nac-sgha",
                  drafts=len(clear) + len(unclear), via="setup-ktm")
            say(f"NAC services loaded on KTM: {len(clear) + len(unclear)} draft rates")
        station_users = db.execute(select(User).where(
            User.is_demo.is_(False), User.role.in_(("STATION_AGENT", "STATION_MANAGER")), User.all_stations.is_(False))).scalars()
        for u in station_users:
            if u.id in move and ktm not in u.stations:
                u.stations.append(ktm)
                audit(db, admin, "user.updated", "user", u.id, ktm.id, stations_added=["KTM"], via="setup-ktm")
                say(f"KTM given to {u.username or u.email}")
            elif not u.stations:
                say(f"{u.username or u.email} has no station now; give one under Administration, Users")
    delete_files_after_commit()


def setup_two_invoices(code: str, name: str, timezone: str, create: bool, mods: list[tuple[str, object]]) -> None:
    """A station checked against two invoices (the airport's and the ground handler's): on the real station, load
    both agreements as draft rates, or bring an already loaded one up to date. With create, the station is made
    when it does not exist yet. Safe to run on every start: each step is skipped when it is already done."""
    from .agreements import qas_doh
    from .models import Contract, Station

    def say(msg: str) -> None:
        print(f"setup-{code.lower()}: {msg}", flush=True)

    with session_scope() as db:
        station = db.execute(select(Station).where(Station.code == code)).scalar_one_or_none()
        if station is not None and station.is_demo:
            say("only the demo station exists; skipped")
            return
        admin = db.execute(select(User).where(User.role == "ADMIN", User.is_demo.is_(False), User.active.is_(True))
                           .order_by(User.created_at)).scalars().first()
        if admin is None:
            say("no real administrator yet; skipped until one exists")
            return
        if station is None:
            if not create:
                say(f"no {code} station yet; skipped")
                return
            station = Station(code=code, name=name, timezone=timezone, record_times=False)
            db.add(station)
            db.flush()
            audit(db, admin, "station.created", "station", station.id, station.id, code=code, via=f"setup-{code.lower()}")
            say(f"station {code} created")
        for key, mod in mods:
            contract = db.execute(select(Contract).where(Contract.reference == mod.CONTRACT_REF)).scalar_one_or_none()
            if contract is None:
                contract, clear, unclear = mod.load(db, station, admin)
                audit(db, admin, "agreement.loaded", "contract", contract.id, station.id, agreement=key,
                      drafts=len(clear) + len(unclear), via=f"setup-{code.lower()}")
                say(f"{mod.VENDOR[1]} loaded on {code}: {len(clear) + len(unclear)} draft rates")
            elif contract.station_id != station.id:
                say(f"{mod.CONTRACT_REF} is held at another station; left as it is")
            elif mod is qas_doh:
                made = qas_doh.add_later_rates(db, contract, admin)
                if made:
                    audit(db, admin, "agreement.loaded", "contract", contract.id, station.id, agreement=key, drafts=len(made),
                          via=f"setup-{code.lower()}")
                    say(f"QAS: {len(made)} draft rates added for April 2025 to March 2027")
            else:
                contract.invoice_kind = mod.INVOICE_KIND
                changed = mod.upgrade(db, contract, admin) if hasattr(mod, "upgrade") else []
                mod.apply_order(db)
                if changed:
                    audit(db, admin, "agreement.updated", "contract", contract.id, station.id, agreement=key,
                          changes="; ".join(changed)[:400], via=f"setup-{code.lower()}")
                    say(f"{mod.VENDOR[1]}: " + "; ".join(changed))
        say("done")


def setup_doh() -> None:
    """Doha: the airport invoice (MATAR) and the ground handling invoice (QAS), on the DOH station the user created."""
    from .agreements import matar_doh, qas_doh
    setup_two_invoices("DOH", "Doha", "Asia/Qatar", False, [("matar-doh", matar_doh), ("qas-doh", qas_doh)])


def move_arrival_services() -> None:
    """Kathmandu: services saved on an arrival go onto its departure flight; cargo in stays on the arrival."""
    from .services.arrival_services import move_to_departures
    with session_scope() as db:
        admin = db.execute(select(User).where(User.role == "ADMIN", User.is_demo.is_(False), User.active.is_(True))
                           .order_by(User.created_at)).scalars().first()
        done = move_to_departures(db, admin)
        print(f"move-arrival-services: {done['services']} service(s) of {done['flights']} arrival(s) moved to the departure; "
              f"{done['no_departure']} arrival(s) have no departure flight recorded; {done['kept']} left because both legs have it", flush=True)


def setup_dxb() -> None:
    """Dubai: the airport invoice (Dubai Airports) and the ground handling invoice (dnata), on the DXB station the user created."""
    from .agreements import dnata_dxb, dxb_airport
    setup_two_invoices("DXB", "Dubai", "Asia/Dubai", False, [("dxb-airport", dxb_airport), ("dnata-dxb", dnata_dxb)])


def setup_phh() -> None:
    """Pokhara: for now the same agreements and services as Kathmandu. Once, when PHH has no contract yet, every
    active KTM contract is copied to PHH with its rates (as they stand at KTM, including later corrections) and its
    handling-charge adjustments. The copied rates are DRAFT: the contract team approves them for Pokhara. The
    station is created when it does not exist. Safe to run on every start."""
    from .models import Contract, RateAdjustment, RateVersion, Station

    def say(msg: str) -> None:
        print(f"setup-phh: {msg}", flush=True)

    with session_scope() as db:
        ktm = db.execute(select(Station).where(Station.code == "KTM", Station.is_demo.is_(False))).scalar_one_or_none()
        if ktm is None:
            say("no real KTM station yet; skipped")
            return
        admin = db.execute(select(User).where(User.role == "ADMIN", User.is_demo.is_(False), User.active.is_(True))
                           .order_by(User.created_at)).scalars().first()
        if admin is None:
            say("no real administrator yet; skipped")
            return
        phh = db.execute(select(Station).where(Station.code == "PHH")).scalar_one_or_none()
        if phh is not None and phh.is_demo:
            say("PHH is a demo station; skipped")
            return
        if phh is None:
            phh = Station(code="PHH", name="Pokhara", timezone="Asia/Kathmandu", record_times=False)
            db.add(phh)
            db.flush()
            audit(db, admin, "station.created", "station", phh.id, phh.id, code="PHH", via="setup-phh")
            say("station PHH created")
        if db.execute(select(Contract.id).where(Contract.station_id == phh.id).limit(1)).first():
            say("done")
            return
        copied = 0
        for c in db.execute(select(Contract).where(Contract.station_id == ktm.id, Contract.active.is_(True))).scalars().all():
            ref = (c.reference[:35] + "-PHH") if not c.reference.endswith("-PHH") else c.reference
            new = Contract(vendor_id=c.vendor_id, station_id=phh.id, reference=ref[:40], currency=c.currency, valid_from=c.valid_from,
                           valid_to=c.valid_to, active=True, payment_terms_days=c.payment_terms_days,
                           escalation_min_pct=c.escalation_min_pct, notes=(f"Copied from KTM ({c.reference}). " + c.notes)[:600],
                           tax_name=c.tax_name, tax_pct=c.tax_pct, invoice_kind=c.invoice_kind)
            db.add(new)
            db.flush()
            for r in db.execute(select(RateVersion).where(RateVersion.contract_id == c.id, RateVersion.status != "RETIRED")).scalars().all():
                db.add(RateVersion(contract_id=new.id, service_code=r.service_code, unit_rate=r.unit_rate, effective_from=r.effective_from,
                                   effective_to=r.effective_to, min_quantity=r.min_quantity, round_up=r.round_up,
                                   on_quotation=r.on_quotation, basis=r.basis, percent=r.percent, percent_of=r.percent_of,
                                   mtow_from_kg=r.mtow_from_kg, mtow_to_kg=r.mtow_to_kg, quantity_from=r.quantity_from,
                                   status="DRAFT", source_note=r.source_note, created_by=admin.id))
                copied += 1
            for a in db.execute(select(RateAdjustment).where(RateAdjustment.contract_id == c.id)).scalars().all():
                db.add(RateAdjustment(contract_id=new.id, code=a.code, label=a.label, percent=a.percent, condition=a.condition,
                                      active=a.active, sort_order=a.sort_order, source_note=a.source_note))
            db.flush()
            audit(db, admin, "agreement.copied", "contract", new.id, phh.id, source=c.reference, via="setup-phh")
            say(f"{c.reference} copied from KTM to PHH as {new.reference}")
        say(f"{copied} draft rate(s) copied" if copied else "KTM has no contract to copy yet")


def setup_ruh() -> None:
    """Riyadh: the airport invoice (Riyadh Airports Company) and the ground handling invoice (Saudi Ground Services)."""
    from .agreements import rac_ruh, sgs_ruh
    setup_two_invoices("RUH", "Riyadh", "Asia/Riyadh", True, [("rac-ruh", rac_ruh), ("sgs-ruh", sgs_ruh)])


def setup_dac() -> None:
    """Dhaka: the airport invoice (CAAB passenger taxes, in BDT and in USD) and the ground handling invoice (Biman)."""
    from .agreements import biman_dac, caab_dac_bdt, caab_dac_usd
    setup_two_invoices("DAC", "Dhaka", "Asia/Dhaka", True,
                       [("caab-dac-bdt", caab_dac_bdt), ("caab-dac-usd", caab_dac_usd), ("biman-dac", biman_dac)])


def load_biman_october() -> None:
    """Dhaka: Biman's October 2026 handling forms (17 handwritten pages), read by Claude on 11 Dec 2026, loaded once
    into the station summary so they can be checked against the pages. Not loaded again once removed."""
    import json
    from pathlib import Path

    from .deps import audit
    from .models import AuditLog, Station, SummaryUpload
    from .services import station_summary as ss
    from .storage import get_storage, new_key

    here = Path(__file__).parent / "data"
    if not (here / "biman_dac_forms_oct2026.json").exists() or not (here / "biman_dac_forms_oct2026.pdf").exists():
        return                                   # a copy without the data files (e.g. from GitHub)
    meta = json.loads((here / "biman_dac_forms_oct2026.json").read_text())
    with session_scope() as db:
        station = db.execute(select(Station).where(Station.code == "DAC")).scalar_one_or_none()
        if station is None or station.is_demo:
            return
        done = db.execute(select(AuditLog.id).where(AuditLog.action.in_(("summary.uploaded", "summary.removed")),
                                                    AuditLog.detail["file"].astext == meta["file_name"],
                                                    AuditLog.station_id == station.id).limit(1)).first()
        if done:
            return
        admin = db.execute(select(User).where(User.role == "ADMIN", User.is_demo.is_(False), User.active.is_(True))
                           .order_by(User.created_at)).scalars().first()
        if admin is None:
            return
        pages = ss.read_form_pages((here / "biman_dac_forms_oct2026.pdf").read_bytes())["pages"]
        storage = get_storage()
        forms = []
        for n, (f, img) in enumerate(zip(meta["forms"], pages), start=1):
            key = new_key("summary-forms", ".jpg")
            storage.put(key, img, "image/jpeg")
            forms.append({"page": n, "status": "ENTERED", "serial": f["serial"], "flight_in": "", "flight_out": f["flight"],
                          "reg": f["reg"], "type": "A320", "std": f"{f['date']}T{f['departure']}", "atd": f"{f['date']}T{f['departure']}",
                          "ata": f"{f['date']}T{f['arrival']}", "items": f["items"], "form_total": f["form_total"],
                          "remark": ("Read from the scan by Claude on 11 Dec 2026: check against the page. " + f["remark"]).strip(),
                          "image": key})
        days = [f["std"][:10] for f in forms]
        from datetime import date as _date
        db.add(SummaryUpload(station_id=station.id, kind="GROUND_HANDLING", invoice_no="Biman forms 129551-129567",
                             period_from=_date.fromisoformat(min(days)), period_to=_date.fromisoformat(max(days)),
                             data={"forms": True, "flights": forms, "summary": []}, warnings=[],
                             file_name=meta["file_name"], uploaded_by=admin.id))
        audit(db, admin, "summary.uploaded", "station", station.id, station_id=station.id, kind="GROUND_HANDLING",
              file=meta["file_name"], forms=len(forms), period=f"{min(days)} to {max(days)}", via="setup-dac (read by Claude)")
        print(f"setup-dac: Biman's October 2026 forms loaded into the summary ({len(forms)} forms)", flush=True)


def load_discrepancy_record() -> None:
    """The admin team's discrepancy record sheet (Jan 2024 to Nov 2026, sent 15 Dec 2026), loaded once into the record.
    Not loaded again once the record has rows or the sheet was imported."""
    from pathlib import Path

    from .models import AuditLog, DiscrepancyRecord
    from .services import discrepancy_record as dr

    path = Path(__file__).parent / "data" / "discrepancy_record_dec2026.xlsx"
    if not path.exists():
        return
    with session_scope() as db:
        if db.execute(select(DiscrepancyRecord.id).limit(1)).first() or db.execute(
                select(AuditLog.id).where(AuditLog.action == "discrepancy_record.imported").limit(1)).first():
            return
        admin = db.execute(select(User).where(User.role == "ADMIN", User.is_demo.is_(False), User.active.is_(True))
                           .order_by(User.created_at)).scalars().first()
        if admin is None:
            return
        rows, warnings = dr.read_excel(path.read_bytes())
        for row in rows:
            db.add(DiscrepancyRecord(**row, created_by=admin.id, updated_by=admin.id))
        audit(db, admin, "discrepancy_record.imported", "discrepancy_record", None, file="Discrepancy_record_1.xlsx",
              rows=len(rows), added=len(rows), warnings=len(warnings), via="setup (sent 15 Dec 2026)")
        print(f"setup: discrepancy record loaded ({len(rows)} rows)", flush=True)


def setup_dmm() -> None:
    """Dammam: the airport invoice (DACO) and the ground handling invoice (Saudi Ground Services)."""
    from .agreements import daco_dmm, sgs_dmm
    setup_two_invoices("DMM", "Dammam", "Asia/Riyadh", True, [("daco-dmm", daco_dmm), ("sgs-dmm", sgs_dmm)])


def setup_kul() -> None:
    """Kuala Lumpur: the airport invoice (KLIA) and the ground handling invoice (Pos Aviation)."""
    from .agreements import klia_kul, pos_kul
    setup_two_invoices("KUL", "Kuala Lumpur", "Asia/Kuala_Lumpur", True, [("klia-kul", klia_kul), ("pos-kul", pos_kul)])


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    ca = sub.add_parser("create-admin")
    ca.add_argument("--email")
    ca.add_argument("--username")
    ca.add_argument("--name", required=True)
    ca.add_argument("--temporary", action="store_true", help="the password must be changed at first sign-in")
    sub.add_parser("check-config")
    sub.add_parser("setup-ktm")
    args = parser.parse_args()
    if args.cmd == "create-admin":
        create_admin(args.email, args.username, args.name, args.temporary)
    elif args.cmd == "setup-ktm":
        try:
            setup_ktm()
        except Exception as exc:  # the system must still start
            print(f"setup-ktm: failed ({exc}); the system starts anyway", flush=True)
        for step in (setup_doh, setup_kul, setup_dxb, setup_dmm, setup_dac, load_biman_october, load_discrepancy_record, setup_ruh, setup_phh, move_arrival_services):
            try:
                step()
            except Exception as exc:  # the system must still start
                print(f"{step.__name__.replace('_', '-')}: failed ({exc}); the system starts anyway", flush=True)
    else:
        s = get_settings()
        print(f"Configuration valid for environment '{s.app_env}'.")


if __name__ == "__main__":
    main()
