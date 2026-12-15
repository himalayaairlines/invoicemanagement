"""Demonstration data. Everything here is synthetic and must be replaced by airline-approved values
before go-live, with one exception: the Doha ground-handling contract, which is loaded from the
signed QAS amendment transcribed in app/agreements/qas_doh.py (flights for it are still invented samples).

    python -m app.seed          # no-op if data already exists; refuses to run in production
"""
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .config import get_settings
from .db import session_scope
from .models import (
    Contract, FlightLog, FlightService, RateVersion, ServiceType, Station, Tolerance, User, Vendor,
)
from .agreements import qas_doh

SERVICES = [("HANDLING", "Ramp handling", "per turn"), ("PAXSVC", "Passenger services", "per passenger"),
            ("GPU", "Ground power unit", "per hour"), ("PUSHBACK", "Pushback", "per movement"),
            ("CLEANING", "Cabin cleaning", "per turn"), ("CATERING", "Catering uplift", "per meal")]
STATIONS = [("KTM", "Kathmandu", "Asia/Kathmandu", "NPR"), ("DOH", "Doha", "Asia/Qatar", "USD"),
            ("DXB", "Dubai", "Asia/Dubai", "AED"), ("KUL", "Kuala Lumpur", "Asia/Kuala_Lumpur", "USD")]
RATES = {  # synthetic unit rates per currency
    "NPR": {"HANDLING": "185000", "PAXSVC": "410", "GPU": "9500", "PUSHBACK": "22000", "CLEANING": "31000", "CATERING": "1150"},
    "USD": {"HANDLING": "1450", "PAXSVC": "3.2", "GPU": "78", "PUSHBACK": "165", "CLEANING": "240", "CATERING": "9.4"},
    "AED": {"HANDLING": "5300", "PAXSVC": "11.5", "GPU": "285", "PUSHBACK": "610", "CLEANING": "880", "CATERING": "34"},
}
TOLERANCES = {"NPR": "100.00", "USD": "1.00", "AED": "5.00"}
FLIGHTS = {"KTM": [("H9671", "ARR", "13:40"), ("H9672", "DEP", "15:10"), ("H9785", "DEP", "22:30")],
           "DOH": [("H9785", "ARR", "01:15"), ("H9786", "DEP", "03:05")],
           "DXB": [("H9563", "ARR", "19:20"), ("H9564", "DEP", "21:00")],
           "KUL": [("H9415", "ARR", "06:50"), ("H9416", "DEP", "08:35")]}


def seed() -> bool:
    """Demo stack: load the demo data into an empty database. No-op if any station exists."""
    if get_settings().is_production:
        sys.exit("Refusing to load synthetic data in production.")
    with session_scope() as db:
        if db.execute(select(Station.id).limit(1)).first():
            return False
        load_demo(db)
    return True


def load_demo(db) -> None:
    """Invented stations, people, contracts, flights and invoices, plus the Doha QAS agreement.
    Every station, vendor, service, tolerance and person created here is marked is_demo, and
    everything else hangs off those, so app.demo.remove_demo can delete exactly this data."""
    if get_settings().is_production:
        raise ValueError("Demo data cannot be loaded in production")
    rnd = random.Random(7)
    today = datetime.now(timezone.utc).date()
    for i, (code, name, unit) in enumerate(SERVICES):
        db.add(ServiceType(code=code, name=name, unit=unit, sort_order=i, category="Sample services", is_demo=True,
                           sgha_section="", common=i < 3))
    for cur, amount in TOLERANCES.items():
        db.add(Tolerance(currency=cur, absolute=Decimal(amount), is_demo=True))
    stations = {c: Station(code=c, name=n, timezone=tz, is_demo=True) for c, n, tz, _ in STATIONS}
    db.add_all(stations.values())

    def user(email, name, role, all_stations=False, st=()):
        u = User(email=email, full_name=name, role=role, all_stations=all_stations, is_demo=True,
                 stations=[stations[s] for s in st])
        db.add(u)
        return u
    agent_ktm = user("agent.ktm@example.test", "Asha Gurung (demo)", "STATION_AGENT", st=("KTM",))
    user("agent.gulf@example.test", "Omar Haddad (demo)", "STATION_AGENT", st=("DOH", "DXB"))
    managers = {"KTM": user("manager.ktm@example.test", "Sita Tamang (demo)", "STATION_MANAGER", st=("KTM",))}
    managers["DOH"] = managers["DXB"] = user("manager.gulf@example.test", "Hamad Karim (demo)", "STATION_MANAGER", st=("DOH", "DXB"))
    managers["KUL"] = user("manager.kul@example.test", "Farah Aziz (demo)", "STATION_MANAGER", st=("KUL",))
    user("contracts1@example.test", "Nirmala Adhikari (demo)", "CONTRACT_TEAM", True)
    user("contracts2@example.test", "Rajan Basnet (demo)", "CONTRACT_TEAM", True)
    admin_a = user("admin1@example.test", "Admin One (demo)", "ADMIN", True)
    admin_b = user("admin2@example.test", "Admin Two (demo)", "ADMIN", True)
    db.flush()

    handlers, caterers = {}, {}
    start = date(today.year - 1, 1, 1)
    now = datetime.now(timezone.utc)
    for code, name, _, cur in STATIONS:
        handlers[code] = Vendor(code=f"SGH{code}", name=f"Synthetic Ground Handling {name}", is_demo=True)
        caterers[code] = Vendor(code=f"SCT{code}", name=f"Synthetic Catering {name}", is_demo=True)
        db.add_all([handlers[code], caterers[code]])
        db.flush()
        for vendor, codes, tag in ((handlers[code], ["HANDLING", "PAXSVC", "GPU", "PUSHBACK", "CLEANING"], "GH"),
                                   (caterers[code], ["CATERING"], "CT")):
            if code == "DOH" and tag == "GH":
                continue  # Doha ground handling is the real QAS agreement, loaded below
            contract = Contract(vendor_id=vendor.id, station_id=stations[code].id, reference=f"SYN-{code}-{tag}-01",
                                currency=cur, valid_from=start, payment_terms_days=30, notes="Synthetic contract")
            db.add(contract)
            db.flush()
            for svc in codes:
                db.add(RateVersion(contract_id=contract.id, service_code=svc, unit_rate=Decimal(RATES[cur][svc]),
                                   effective_from=start, status="APPROVED", source_note="Synthetic tariff",
                                   created_by=admin_a.id, approved_by=admin_b.id, approved_at=now))
            if code == "KTM" and tag == "GH":  # a pending increase, to show draft rate status
                db.add(RateVersion(contract_id=contract.id, service_code="HANDLING",
                                   unit_rate=Decimal("192500"), effective_from=today + timedelta(days=20),
                                   status="DRAFT", source_note="Synthetic proposed revision", created_by=admin_a.id))

    # Two weeks of submitted flight logs, plus drafts and a returned record for today.
    logged: dict[str, list[FlightLog]] = {c: [] for c in stations}
    for code, _, tzname, _ in STATIONS:
        tz = ZoneInfo(tzname)
        local_today = datetime.now(tz).date()
        for back in range(14, -1, -1):
            day = local_today - timedelta(days=back)
            for flight, movement, sched in FLIGHTS[code]:
                hh, mm = map(int, sched.split(":"))
                sched_at = datetime.combine(day, time(hh, mm), tzinfo=tz)
                if back == 0 and sched_at > datetime.now(tz):
                    continue
                pax = rnd.randint(118, 172)
                # yesterday is still with the sector manager; older days are verified
                status = "DRAFT" if back == 0 else "SUBMITTED" if back == 1 else "VERIFIED"
                other = "DOH" if code == "KTM" else "KTM"
                log = FlightLog(station_id=stations[code].id, operating_date=day, flight_number=flight,
                                movement=movement, departure_date=day, arrival_date=day,
                                route_from=other if movement == "ARR" else code, route_to=code if movement == "ARR" else other,
                                aircraft_reg=rnd.choice(["9N-ALM", "9N-ALV", "9N-ALW"]),
                                aircraft_type="A320", scheduled_at=sched_at,
                                actual_at=sched_at + timedelta(minutes=rnd.randint(-8, 35)),
                                pax_adult=pax, pax_child=rnd.randint(2, 14), pax_infant=rnd.randint(0, 4),
                                status=status, created_by=agent_ktm.id,
                                submitted_by=agent_ktm.id if status != "DRAFT" else None,
                                submitted_at=now if status != "DRAFT" else None,
                                verified_by=managers[code].id if status == "VERIFIED" else None,
                                verified_at=now if status == "VERIFIED" else None)
                qty = {"PAXSVC": pax, "GPU": rnd.choice(["0.5", "1", "1.5"]), "CLEANING": 1}
                if movement == "DEP":
                    qty.update({"HANDLING": 1, "PUSHBACK": 1, "CATERING": pax + 6})
                if code == "DOH":
                    qty = {"CATERING": pax + 6} if movement == "DEP" else {}
                for svc, q in qty.items():
                    vendor = caterers[code] if svc == "CATERING" else handlers[code]
                    log.services.append(FlightService(service_code=svc, vendor_id=vendor.id, quantity=Decimal(str(q))))
                db.add(log)
                logged[code].append(log)
        if code == "KTM":
            returned = next(l for l in logged[code] if l.status == "SUBMITTED" and l.operating_date == local_today - timedelta(days=1))
            returned.status = "RETURNED"
            returned.return_reason = "Passenger count does not match the load sheet (synthetic example)."
    db.flush()

    seed_qas_doha(db, stations["DOH"], admin_a, admin_b, managers["DOH"], agent_ktm, now)


def seed_qas_doha(db, station, admin_a, admin_b, manager, agent, now) -> None:
    """The real QAS agreement, with invented sample flights inside the period the document gives
    rates for (to 31 March 2025). The four amounts that are unclear in the scan stay
    as unapproved drafts; everything else is approved by the second demo administrator."""
    contract, clear, _unclear = qas_doh.load(db, station, admin_a, demo=True)
    for rate in clear:
        rate.status, rate.approved_by, rate.approved_at = "APPROVED", admin_b.id, now
    db.flush()
    vendor_id = contract.vendor_id
    tz = ZoneInfo(station.timezone)

    def flight(day, number, movement, hhmm, pax, services, not_used=()):
        hh, mm = map(int, hhmm.split(":"))
        sched = datetime.combine(day, time(hh, mm), tzinfo=tz)
        log = FlightLog(station_id=station.id, operating_date=day, flight_number=number, movement=movement,
                        departure_date=day, arrival_date=day,
                        route_from="KTM" if movement == "ARR" else station.code,
                        route_to=station.code if movement == "ARR" else "KTM",
                        aircraft_reg="9N-ALM", aircraft_type="A320", scheduled_at=sched,
                        actual_at=sched + timedelta(minutes=9), pax_adult=pax, pax_child=6, pax_infant=1,
                        status="VERIFIED", created_by=agent.id, submitted_by=agent.id, submitted_at=now,
                        verified_by=manager.id, verified_at=now)
        for code, q in services.items():
            log.services.append(FlightService(service_code=code, vendor_id=vendor_id, quantity=Decimal(str(q))))
        for code, why in not_used:
            log.services.append(FlightService(service_code=code, vendor_id=vendor_id, quantity=Decimal("0"),
                                              not_used=True, note=why))
        db.add(log)
        return log

    days = [date(2025, 2, 10) + timedelta(days=i) for i in range(4)]
    for i, day in enumerate(days):
        pax = 150 + i * 4
        flight(day, "H9785", "ARR", "01:15", pax, {"PAX_BUS": 2, "PRM_WCHR": 1 + i % 2})
        extra = {"MANPOWER_SK": "1.5"} if i == 1 else {"CREW_TRANSPORT": 1} if i == 2 else {}
        unused = [("PUSH_ADDL_NB", "One push only; no second push was requested")] if i == 3 else []
        flight(day, "H9786", "DEP", "03:05", pax, {
            "TURN_A320": 1, "GPU_28V_NB": "0.5", "CUTE": pax + 7, "DCS": pax + 7, "LAVATORY": 1, "WATER": 1, **extra}, unused)
    db.flush()


if __name__ == "__main__":
    print("Synthetic data loaded." if seed() else "Data already present; nothing changed.")
