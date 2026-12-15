"""KTM station: the service list for Kathmandu, taken from the Nepal Airlines Corporation (NAC)
Ground Handling Charge Note. Other stations get the standard format.

The charge note (form "Ground Handling Charge Note [Schedule/Charter]", Kantipath, Kathmandu) lists
what NAC charges a carrier for one flight at KTM. Each line of the note becomes one service that the
station records and the sector manager verifies.

Rates: NAC's tariff is not part of the note. The amounts below are the ones written on charge note
no. 3530 of 16 Nov 2020 (H9 7701/7702, A320 cargo charter, MTOW 77,000 kg). They are loaded only as
unapproved drafts so the services appear for the station; check them against NAC's current tariff
before approving. Lines charged as a percentage of the basic charge carry no rate (0).

Not loaded as services: the totals (C, E, G, I, K, M, O) and VAT (N, 13% of M), which are worked out
from the lines; and H2 (charter cargo charge), which NAC works out from the incoming and outgoing
cargo recorded here.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Contract, RateVersion, ServiceType, Station, User, Vendor

CONTRACT_REF = "KTM-STATION"
TITLE = "KTM station"
CATEGORY = "KTM station"
VENDOR = ("NAC", "Nepal Airlines Corporation")
CURRENCY = "USD"
STATION_HINT = "KTM"
START, END = date(2020, 11, 16), None
NOTES = ("KTM station format: services from the NAC Ground Handling Charge Note, Kathmandu. Draft amounts copied from charge note "
         "no. 3530 of 16 Nov 2020 (A320 cargo charter); confirm against NAC's current tariff before approval. "
         "VAT 13% is added by NAC on the total.")
TAX = ("VAT", "13")
BASIC = "NAC_GH_MTOW,NAC_EXTRA_SEAT"          # C on the note = A + B
# Lines charged as a percentage: code -> (percent, of which services; "" = everything before it)
PERCENT = {"NAC_SLACK_HOUR": ("-5", BASIC), "NAC_PEAK_SCHEDULE": ("5", BASIC), "NAC_PEAK_CHARTER": ("25", BASIC),
           "NAC_BEYOND_3H": ("25", "")}
EXAMPLE = "From charge note 3530, 16 Nov 2020 (A320 charter); not a tariff"

# (code, line on the note, service, unit, category, draft rate or None, common, note)
SERVICES = [
    ("NAC_GH_MTOW", "A", "Ground handling charge as per MTOW of aircraft", "per flight", CATEGORY, "2266", True,
     EXAMPLE + ": A320, MTOW 77,000 kg"),
    ("NAC_EXTRA_SEAT", "B", "Extra seat charge", "per extra seat", CATEGORY, None, False,
     "Amount not shown on the charge note"),
    ("NAC_CARGO_IN", "D", "Cargo carried, incoming", "per kg", CATEGORY, "0.06", True, EXAMPLE + ": USD 0.06 per kg"),
    ("NAC_CARGO_OUT", "D", "Cargo carried, outgoing", "per kg", CATEGORY, "0.06", True, EXAMPLE + ": USD 0.06 per kg"),
    ("NAC_SLACK_HOUR", "F1", "Arriving at slack hour, schedule flight (less 5% of basic charge)", "per flight",
     CATEGORY, None, False, "5% of the basic charge (C), deducted"),
    ("NAC_PEAK_SCHEDULE", "F2", "Arriving at peak hour, schedule flight (add 5% of basic charge)", "per flight",
     CATEGORY, None, False, "5% of the basic charge (C)"),
    ("NAC_PEAK_CHARTER", "H1", "Peak hour flight, charter (add 25% of basic charge)", "per flight",
     CATEGORY, None, False, "25% of the basic charge (C)"),
    ("NAC_POTABLE_WATER", "J", "Potable water", "per uplift", CATEGORY, "70", False, EXAMPLE),
    ("NAC_HIGH_LOADER", "J", "High loader", "per hour", CATEGORY, "340", False, EXAMPLE + ": 1 for 1 hour"),
    ("NAC_BELT_LOADER", "J", "Belt loader", "per hour", CATEGORY, "125", False, EXAMPLE + ": 1 for 1 hour"),
    ("NAC_MANPOWER", "J", "Unskilled manpower", "per person per hour (6 people for 2 hours = 12)",
     CATEGORY, "10", False, EXAMPLE + ": USD 120 for 6 people x 2 hours"),
    ("NAC_BEYOND_3H", "L", "Beyond 3 hours on ground or night stop (add 25%)", "per flight", CATEGORY, None, False,
     "25% of the total before VAT (M), if applicable"),
]


def summary() -> dict:
    return {"title": TITLE, "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY, "station_hint": STATION_HINT,
            "valid_from": START.isoformat(), "valid_to": None, "services": len(SERVICES),
            "rates": len(SERVICES), "unclear": 0}


def load(db: Session, station: Station, entered_by: User, demo: bool = False) -> tuple[Contract, list[RateVersion], list[RateVersion]]:
    """Create the vendor, catalogue entries, contract and DRAFT rates. Returns (contract, drafts, [])."""
    if db.execute(select(Contract).where(Contract.reference == CONTRACT_REF)).scalar_one_or_none():
        raise ValueError(f"Contract {CONTRACT_REF} is already loaded")
    vendor = db.execute(select(Vendor).where(Vendor.code == VENDOR[0])).scalar_one_or_none()
    if vendor is None:
        vendor = Vendor(code=VENDOR[0], name=VENDOR[1], is_demo=demo)
        db.add(vendor)
        db.flush()
    contract = Contract(vendor_id=vendor.id, station_id=station.id, reference=CONTRACT_REF, currency=CURRENCY,
                        valid_from=START, valid_to=END, notes=NOTES, tax_name=TAX[0], tax_pct=Decimal(TAX[1]))
    db.add(contract)
    db.flush()
    drafts: list[RateVersion] = []
    for order, (code, line, name, unit, category, rate, common, note) in enumerate(SERVICES, start=200):
        if db.get(ServiceType, code) is None:
            db.add(ServiceType(code=code, name=name, unit=unit, category=category, sgha_section=f"Line {line}",
                               common=common, sort_order=order, is_demo=demo))
            db.flush()
        pct = PERCENT.get(code)
        rv = RateVersion(contract_id=contract.id, service_code=code, unit_rate=Decimal(rate or "0"), effective_from=START,
                         basis="PERCENT" if pct else "UNIT", percent=Decimal(pct[0]) if pct else None,
                         percent_of=pct[1] if pct else "", status="DRAFT", created_by=entered_by.id, source_note=f"{CONTRACT_REF} line {line}. {note}"[:200])
        db.add(rv)
        drafts.append(rv)
    db.flush()
    return contract, drafts, []
