"""Builds an isolated station/vendor/contract world per test, so tests never share rows."""
import itertools
import random
import string
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import (
    ApprovalPermission, Contract, RateVersion, ServiceType, Station, Tolerance, User, Vendor,
)
from app.security import COOKIE_NAME, create_token

_counter = itertools.count(1)
SERVICES = ["HANDLING", "PAXSVC", "GPU"]
RATES = {"HANDLING": "1000", "PAXSVC": "2.5", "GPU": "80"}


def uniq(n=3):
    return "".join(random.choices(string.ascii_uppercase, k=n))


class World:
    def __init__(self, db, timezone_name="Asia/Kathmandu", currency="USD"):
        self.db = db
        for i, code in enumerate(SERVICES):
            if db.get(ServiceType, code) is None:
                db.add(ServiceType(code=code, name=code.title(), unit="unit", sort_order=i))
        if db.get(Tolerance, currency) is None:
            db.add(Tolerance(currency=currency, absolute=Decimal("1.00")))
        self.currency = currency
        self.station = self.new_station(timezone_name)
        self.other_station = self.new_station(timezone_name)
        self.vendor = Vendor(code=f"V{next(_counter)}{uniq()}", name=f"Vendor {uniq(6)}")
        db.add(self.vendor)
        db.flush()
        self.admin = self.user("ADMIN", all_stations=True)
        self.admin2 = self.user("ADMIN", all_stations=True)
        self.contract = self.new_contract(self.station, self.vendor)
        self.other_contract = self.new_contract(self.other_station, self.vendor)
        self.agent = self.user("STATION_AGENT", stations=[self.station])
        self.manager = self.user("STATION_MANAGER", stations=[self.station])
        self.other_agent = self.user("STATION_AGENT", stations=[self.other_station])
        self.other_manager = self.user("STATION_MANAGER", stations=[self.other_station])
        db.commit()
        self.today = datetime.now(timezone.utc).date() - timedelta(days=1)

    def new_station(self, tz):
        while True:
            code = uniq(3)
            if not self.db.execute(select(Station).where(Station.code == code)).first():
                break
        s = Station(code=code, name=f"Station {code}", timezone=tz)
        self.db.add(s)
        self.db.flush()
        return s

    def new_contract(self, station, vendor, rates=RATES):
        c = Contract(vendor_id=vendor.id, station_id=station.id, reference=f"C-{next(_counter)}-{uniq(5)}",
                     currency=self.currency, valid_from=date(2020, 1, 1))
        self.db.add(c)
        self.db.flush()
        for code, rate in rates.items():
            self.db.add(RateVersion(contract_id=c.id, service_code=code, unit_rate=Decimal(rate),
                                    effective_from=date(2020, 1, 1), status="APPROVED", created_by=self.admin.id,
                                    approved_by=self.admin2.id, approved_at=datetime.now(timezone.utc)))
        return c

    def user(self, role, stations=(), all_stations=False, limit=None, handoff=False):
        u = User(email=f"{role.lower()}{next(_counter)}{uniq(4).lower()}@example.test", full_name=f"{role} {uniq(4)}",
                 role=role, all_stations=all_stations, stations=list(stations))
        self.db.add(u)
        self.db.flush()
        if limit or handoff:
            self.db.add(ApprovalPermission(user_id=u.id, currency=self.currency,
                                           approve_limit=Decimal(limit) if limit else None, can_handoff=handoff))
        return u

    def client(self, user=None):
        c = TestClient(app, headers={"X-Requested-With": "afin"})
        if user is not None:
            c.cookies.set(COOKIE_NAME, create_token(str(user.id)))
        return c

    # ---- high-level helpers ----
    def row(self, flight="H9100", movement="DEP", **over):
        base = {"flight_number": flight, "movement": movement, "aircraft_reg": "9N-ALM", "aircraft_type": "A320",
                "scheduled_local": "10:00", "actual_local": "10:12", "pax_adult": "150", "pax_child": "4",
                "pax_infant": "1", "remarks": "", "services": {"HANDLING": "1", "PAXSVC": "155", "GPU": "1.5"}}
        base.update(over)
        return base

    def complete(self, rows, station=None, day=None):
        """Fill in Departure from / Arrival in and the dates from the row's movement (ARR or DEP here)."""
        station = station or self.station
        day = str(day or self.today)
        out = []
        for row in rows:
            row = dict(row)
            movement = row.pop("movement", "DEP")
            here, there = ("route_to", "route_from") if movement == "ARR" else ("route_from", "route_to")
            row.setdefault(here, station.code)
            row.setdefault(there, "DOH")
            row.setdefault("departure_date", day)
            row.setdefault("arrival_date", day)
            out.append(row)
        return out

    def save(self, rows, station=None, day=None, user=None):
        station = station or self.station
        return self.client(user or self.agent).put("/api/flight-logs/bulk", json={
            "station_id": str(station.id), "rows": self.complete(rows, station, day)})

    def log_flights(self, rows, submit=True, station=None, agent=None, day=None, verify=None):
        """Agent saves and submits; the sector manager verifies (unless verify=False)."""
        station, agent = station or self.station, agent or self.agent
        verify = submit if verify is None else verify
        c = self.client(agent)
        r = self.save(rows, station, day, agent)
        assert r.status_code == 200, r.text
        saved = r.json()["rows"]
        if submit:
            r = c.post("/api/flight-logs/submit", json={"ids": [x["id"] for x in saved]})
            assert r.status_code == 200, r.text
            saved = r.json()["rows"]
        if verify:
            r = self.client(self.manager).post("/api/flight-logs/verify", json={
                "ids": [x["id"] for x in saved], "verified_by_name": "Sita Tamang"})
            assert r.status_code == 200, r.text
            saved = r.json()["rows"]
        return saved

    def rate(self, code, **changes):
        from app.models import RateVersion
        r = self.db.execute(select(RateVersion).where(RateVersion.contract_id == self.contract.id,
                                                      RateVersion.service_code == code)).scalar_one()
        for k, v in changes.items():
            setattr(r, k, v)
        self.db.commit()
        return r
