"""Hamad International Airport, Doha (DOH): MATAR Schedule of Charges, Annex IV, effective 1 July 2026.

Qatar Company for Airports Operation and Management (MATAR) bills the airport invoice: landing, parking,
passenger loading bridge, bridge-mounted and fixed stand equipment, passenger charges and the air cargo
terminal fee. All amounts in QAR. Every row below is one line of the schedule.

How each clause is held:
- Landing (section 2): a fixed part plus an amount per 1,000 kg of MTOW or part thereof, by MTOW band.
  The flight's MTOW must be entered; the quantity of the per-1,000-kg line is worked out from it.
- Parking (section 3): 10% of the landing charge for each 24 hours or part; it starts 2 hours after landing.
  The station records the number of 24-hour periods.
- PLB, GPU, ACU, FEGP (sections 4 to 6): per block or part of a block; the first 10 minutes are free and a
  100% rebate applies when bridge or stand equipment is not available. The station records the blocks charged.
- Passenger charges (section 7): per departing or transfer passenger; infants without a seat, same-aircraft
  transit, crew on duty and involuntary rerouting are exempt, so the station records the chargeable number.
- Section 10: 50% reduction for an aircraft that takes off and returns for technical or weather reasons.
  This is not worked out automatically; type the reduced amount on that flight.

Loaded as DRAFT rates; a second contract-team member approves them after checking against the schedule.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Contract, RateVersion, ServiceType, Station, User, Vendor

CONTRACT_REF = "MATAR-HIA-SOC-2026-07"
VENDOR = ("MATAR", "Qatar Company for Airports Operation and Management (MATAR)")
CURRENCY = "QAR"
START = date(2026, 7, 1)
INVOICE_KIND = "AIRPORT"
STATION_HINT = "DOH"
NOTES = ("HIA Schedule of Charges (Annex IV), effective 1 July 2026. Narrowbody = ICAO code A, B, C; widebody = D, E, F. "
         "Parking accrues from 2 hours after landing. PLB/GPU/ACU/FEGP: first 10 minutes free, charged per block or part; "
         "100% rebate if the equipment is unavailable. 50% reduction when an aircraft returns for technical or weather reasons. "
         "Exempt from passenger charges: infants without a seat, same-aircraft transit, crew on duty, involuntary rerouting.")
UNCLEAR = "UNIT NOT STATED"

LANDING = "Airport invoice: landing and parking"
STAND = "Airport invoice: bridge and stand"
PAX = "Airport invoice: passenger charges"
CARGO = "Airport invoice: air cargo terminal"
NB = "A319,A320"

# (code, section, service, unit, category, aircraft types, rates, options)
#   rates: [(amount, mtow_from_kg, mtow_to_kg)];  options: up = per block or part, from = quantity source,
#   percent = (percent, of codes), unclear = what the schedule leaves open
FLEET_MTOW = (70000, 77000)          # A319, A320
# Earlier ways the landing charge was held: fixed + per-1,000-kg lines, then one line priced by aircraft weight.
OLD_LANDING = ("MATAR_LANDING_FIXED", "MATAR_LANDING_MTOW", "MATAR_LANDING")
LANDING_CODES = {"A319": "MATAR_LANDING_A319", "A320": "MATAR_LANDING_A320"}


def landing_charge(mtow_kg: int) -> Decimal:
    """Section 2: up to 7,000 kg QAR 85 flat; to 136,000 kg QAR 150 + 13 per 1,000 kg or part; above, 300 + 14."""
    tonnes = -(-mtow_kg // 1000)
    if mtow_kg <= 7000:
        return Decimal(85)
    return Decimal(150 + 13 * tonnes) if mtow_kg <= 136000 else Decimal(300 + 14 * tonnes)


SERVICES = [
    # A landing charge for each aircraft type, worked out from its MTOW: the station records the one that landed.
    ("MATAR_LANDING_A319", "2", "Landing charge A319 (MTOW 70,000 kg)", "per landing", LANDING, None,
     [(str(landing_charge(70000)), None, None)], {}),
    ("MATAR_LANDING_A320", "2", "Landing charge A320 (MTOW 77,000 kg)", "per landing", LANDING, None,
     [(str(landing_charge(77000)), None, None)], {}),
    ("MATAR_PARKING", "3", "Parking charge, 10% of the landing charge per 24 hours or part (from 2 hours after landing)",
     "per 24 hours or part", LANDING, None, [], {"percent": ("10", "MATAR_LANDING_A319,MATAR_LANDING_A320"), "up": True}),
    ("MATAR_PLB_NB", "4", "Aerobridge usage charge (passenger loading bridge, PLB), narrowbody", "per 2-hour block or part", STAND, NB, [("530", None, None)], {"up": True}),
    ("MATAR_GPU_NB", "5.1", "GPU usage charge (bridge ground power unit), narrowbody", "per 1-hour block or part", STAND, NB, [("610", None, None)], {"up": True}),
    ("MATAR_ACU_NB", "5.2", "ACU usage charge (bridge air conditioning unit), narrowbody", "per 1-hour block or part", STAND, NB, [("610", None, None)], {"up": True}),
    ("MATAR_FEGP_NB", "6.1", "Fixed electrical ground power (FEGP), remote stand, narrowbody", "per 1-hour block or part", STAND, NB,
     [("610", None, None)], {"up": True}),
    ("MATAR_PLB_WB", "4", "Passenger loading bridge (PLB), widebody", "per 2-hour block or part", STAND, None, [("610", None, None)], {"up": True}),
    ("MATAR_GPU_WB", "5.1", "Bridge ground power unit (GPU), widebody", "per 1-hour block or part", STAND, None, [("720", None, None)], {"up": True}),
    ("MATAR_ACU_WB", "5.2", "Bridge air conditioning unit (ACU), widebody", "per 1-hour block or part", STAND, None, [("830", None, None)], {"up": True}),
    ("MATAR_FEGP_WB", "6.1", "Fixed electrical ground power (FEGP), remote stand, widebody", "per 1-hour block or part", STAND, None,
     [("720", None, None)], {"up": True}),
    ("MATAR_ADF_DEP", "7.1", "Airport development fee (ADF), departing passenger", "per passenger", PAX, None, [("60", None, None)], {}),
    ("MATAR_ADF_TRF", "7.1", "Airport development fee (ADF), transfer passenger", "per passenger", PAX, None, [("60", None, None)], {}),
    ("MATAR_PFC_DEP", "7.2", "Passenger facility charge (PFC), departing passenger", "per passenger", PAX, None, [("60", None, None)], {}),
    ("MATAR_PFC_TRF", "7.2", "Passenger facility charge (PFC), transfer passenger", "per passenger", PAX, None, [("60", None, None)], {}),
    ("MATAR_PSSF_DEP", "7.3", "Passenger safety and security fee (PSSF), departing passenger", "per passenger", PAX, None, [("10", None, None)], {}),
    ("MATAR_PSSF_TRF", "7.3", "Passenger safety and security fee (PSSF), transfer passenger", "per passenger", PAX, None, [("10", None, None)], {}),
    ("MATAR_CUTE", "7.4", "Common user terminal equipment (CUTE), departing passenger originating in Qatar", "per passenger", PAX, None,
     [("5.5", None, None)], {}),
    ("MATAR_IFACT_IN", "8", "Infrastructure fee for air cargo terminal (IFACT), inbound", "unit not stated", CARGO, None,
     [("10", None, None)], {"unclear": "the schedule gives QAR 10 for inbound shipments without the unit (per shipment or per kg)"}),
    ("MATAR_IFACT_TRANSIT", "8", "Infrastructure fee for air cargo terminal (IFACT), transit", "unit not stated", CARGO, None,
     [("10", None, None)], {"unclear": "the schedule gives QAR 10 for transit shipments without the unit (per shipment or per kg)"}),
]


# The lines of MATAR's tax invoice, in its order: already on every new Doha flight at quantity 0.
PRESELECTED = ["MATAR_LANDING_A319", "MATAR_LANDING_A320", "MATAR_PARKING", "MATAR_PLB_NB", "MATAR_GPU_NB", "MATAR_ACU_NB", "MATAR_FEGP_NB",
               "MATAR_ADF_DEP", "MATAR_PFC_DEP", "MATAR_PSSF_DEP"]


def apply_order(db: Session) -> None:
    """The invoice's lines first, in the invoice's order, then the rest of the schedule."""
    for i, row in enumerate(SERVICES):
        st = db.get(ServiceType, row[0])
        if st is None:
            continue
        st.name, st.unit, st.category, st.aircraft_types = row[2], row[3], row[4], row[5]
        st.preselected = row[0] in PRESELECTED
        st.sort_order = 600 + PRESELECTED.index(row[0]) if st.preselected else 620 + i
    db.flush()


def upgrade(db: Session, contract: Contract, entered_by: User) -> list[str]:
    """Bring a contract loaded from an earlier version up to date: a landing charge for the A319 and one for the
    A320 in place of the earlier landing lines, parking as 10% of whichever landed, and the invoice's order.
    Flights that recorded an earlier landing line keep their landing under their aircraft's line."""
    from ..models import FlightLog, FlightService
    done: list[str] = []
    live = lambda c: db.execute(select(RateVersion).where(RateVersion.contract_id == contract.id, RateVersion.service_code == c,
                                                          RateVersion.status != "RETIRED")).scalars().all()
    for code, section, name, unit, category, aircraft, rates, _opts in SERVICES[:2]:
        if db.get(ServiceType, code) is None:
            db.add(ServiceType(code=code, name=name, unit=unit, category=category, sgha_section=f"SoC {section}",
                               common=False, aircraft_types=aircraft, sort_order=600))
            db.flush()
        if not live(code):
            for amount, lo, hi in rates:
                db.add(RateVersion(contract_id=contract.id, service_code=code, unit_rate=Decimal(amount), mtow_from_kg=lo, mtow_to_kg=hi,
                                   effective_from=START, status="DRAFT", created_by=entered_by.id,
                                   source_note=f"MATAR Schedule of Charges 1 Jul 2026, section {section}: 150 + 13 per 1,000 kg of MTOW or part"[:200]))
            done.append(f"{name} added")
    db.flush()
    # Flights: an earlier landing line becomes the landing charge of the flight's aircraft; the per-1,000-kg line goes.
    for fs in db.execute(select(FlightService).where(FlightService.service_code.in_(OLD_LANDING))).scalars().all():
        log = db.get(FlightLog, fs.flight_log_id)
        new = LANDING_CODES.get(log.aircraft_type, LANDING_CODES["A320"])
        has_new = db.execute(select(FlightService).where(FlightService.flight_log_id == fs.flight_log_id,
                                                         FlightService.service_code == new)).scalars().first()
        if fs.service_code != "MATAR_LANDING_MTOW" and has_new is None:
            fs.service_code = new
            db.flush()
        else:
            db.delete(fs)
        done.append("landing lines of recorded flights converted")
    db.flush()
    for old in OLD_LANDING:
        for rv in live(old):
            if rv.status == "DRAFT":
                db.delete(rv)
            else:
                rv.status = "RETIRED"
            done.append(f"{old} rate withdrawn")
        db.flush()
        st = db.get(ServiceType, old)
        if st is not None:
            if db.execute(select(RateVersion.id).where(RateVersion.service_code == old)).first() is None:
                db.delete(st)
            else:
                st.preselected = False
    of = SERVICES[2][7]["percent"][1]
    for rv in live("MATAR_PARKING"):
        if rv.percent_of != of:
            if rv.status == "DRAFT":
                rv.percent_of = of
            else:      # an approved rate is not rewritten: it is withdrawn and a new draft waits for approval
                rv.status = "RETIRED"
                db.flush()
                db.add(RateVersion(contract_id=contract.id, service_code="MATAR_PARKING", unit_rate=Decimal(0), basis="PERCENT",
                                   percent=rv.percent, percent_of=of, effective_from=rv.effective_from, round_up=rv.round_up,
                                   status="DRAFT", created_by=entered_by.id, source_note=rv.source_note))
            done.append("parking set to 10% of the landing charge of the aircraft that landed")
    contract.invoice_kind = INVOICE_KIND
    db.flush()
    apply_order(db)
    return sorted(set(done))


def summary() -> dict:
    return {"title": "Doha, MATAR airport charges", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": None, "services": len(SERVICES),
            "rates": sum(max(len(s[6]), 1) for s in SERVICES), "unclear": sum(1 for s in SERVICES if s[7].get("unclear"))}


def load(db: Session, station: Station, entered_by: User, demo: bool = False) -> tuple[Contract, list[RateVersion], list[RateVersion]]:
    """Create the vendor, catalogue entries, contract and DRAFT rates. Returns (contract, clear, unclear)."""
    if db.execute(select(Contract).where(Contract.reference == CONTRACT_REF)).scalar_one_or_none():
        raise ValueError(f"Contract {CONTRACT_REF} is already loaded")
    vendor = db.execute(select(Vendor).where(Vendor.code == VENDOR[0])).scalar_one_or_none()
    if vendor is None:
        vendor = Vendor(code=VENDOR[0], name=VENDOR[1], is_demo=demo)
        db.add(vendor)
        db.flush()
    contract = Contract(vendor_id=vendor.id, station_id=station.id, reference=CONTRACT_REF, currency=CURRENCY, valid_from=START,
                        notes=NOTES[:600], invoice_kind=INVOICE_KIND, tax_pct=None)
    db.add(contract)
    db.flush()
    clear: list[RateVersion] = []
    unclear: list[RateVersion] = []
    for order, (code, section, name, unit, category, aircraft, rates, opts) in enumerate(SERVICES, start=600):
        if db.get(ServiceType, code) is None:
            db.add(ServiceType(code=code, name=name, unit=unit, category=category, sgha_section=f"SoC {section}", is_demo=demo,
                               common=False, aircraft_types=aircraft, sort_order=order))
            db.flush()
        note = f"MATAR Schedule of Charges 1 Jul 2026, section {section}"
        if opts.get("unclear"):
            note = f"{UNCLEAR}: {opts['unclear']}. " + note
        common = dict(contract_id=contract.id, service_code=code, effective_from=START, status="DRAFT", created_by=entered_by.id,
                      round_up=bool(opts.get("up")), source_note=note[:200])
        made = []
        if opts.get("percent"):
            pct, of = opts["percent"]
            made.append(RateVersion(unit_rate=Decimal(0), basis="PERCENT", percent=Decimal(pct), percent_of=of, **common))
        for amount, lo, hi in rates:
            made.append(RateVersion(unit_rate=Decimal(amount), mtow_from_kg=lo, mtow_to_kg=hi, quantity_from=opts.get("from", ""), **common))
        for rv in made:
            db.add(rv)
            (unclear if opts.get("unclear") else clear).append(rv)
    apply_order(db)
    return contract, clear, unclear
