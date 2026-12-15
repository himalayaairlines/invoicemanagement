"""Actual cost of a flight as per contract: the services the station recorded (and the sector manager
verified), priced with the APPROVED rates in force on the operating date.

Per contract (so per currency, never mixed):
  unit line     = rate x chargeable quantity, where the chargeable quantity is the quantity used,
                  raised to the agreed minimum and rounded up to a whole unit where the rate says so;
                  for a rate with MTOW bands, the band that contains the flight's MTOW is used
  adjustable    = the handling charge: base rate x (1 + the applicable adjustments added together, e.g.
                  -10% Nepali-registered international + 30% charter = +20%), then an air turn back adds
                  50% (no load change) or 100% (load changed) of that adjusted rate
  percent line  = percent x (the listed services' amounts, or everything worked out before it) x quantity
  typed amount  = where the station typed an amount for a service, that amount is used instead
  VAT line      = a tax on other charges worked out by itself on every flight (Dhaka: E5, 15% of BD, P7 and P8),
                  whether or not the station logged it; shown under the gross total
  subtotal      = sum of the lines; tax = subtotal x the contract's tax %; total = subtotal + tax
                  (gross = the lines other than VAT lines; vat = the VAT lines; gross + vat = subtotal)
Amounts are rounded half-up to 2 decimals per line. Anything that cannot be priced is listed as a
problem and left out of the total, so a total is never silently understated without a warning.
"""
import uuid
from collections import defaultdict
from types import SimpleNamespace
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..models import Aircraft, Contract, FlightLog, RateAdjustment, RateVersion, ServiceType

CENT = Decimal("0.01")
# VAT worked out on the flight's other charges: always one per flight, as a percentage of the charges it is levied on.
VAT_CODES = ("CAAB_E5_BD", "CAAB_E5_P7", "CAAB_E5_P8")


def _money(v: Decimal) -> str:
    return f"{v.quantize(CENT, rounding=ROUND_HALF_UP):f}"


def _num(v: Decimal | None) -> str | None:
    return None if v is None else f"{v.normalize():f}"


class RateBook:
    """Approved rates of one station's contracts, loaded once and reused for many flights."""

    def __init__(self, db: Session, station_id: uuid.UUID, date_from: date, date_to: date, include_drafts: bool = False):
        """include_drafts: price with a draft rate where no rate is approved yet (marked as draft),
        so the station sees an amount while the contract team is still approving the rates."""
        self.contracts = {c.id: c for c in db.execute(select(Contract).where(Contract.station_id == station_id)).scalars()}
        self.rates: dict[tuple[uuid.UUID, str], list[RateVersion]] = defaultdict(list)
        if self.contracts:
            # Earlier rates too: a flight after the last rate's end date uses that rate until a new one is entered.
            for r in db.execute(select(RateVersion).where(
                    RateVersion.contract_id.in_(self.contracts), RateVersion.status == "APPROVED",
                    RateVersion.effective_from <= date_to)).scalars():
                self.rates[(r.contract_id, r.service_code)].append(r)
        self.names = {s.code: s for s in db.execute(select(ServiceType)).scalars()}
        self.aircraft_mtow = {a.registration: a.mtow_kg for a in db.execute(select(Aircraft)).scalars() if a.mtow_kg}
        draft_rows = list(db.execute(select(RateVersion).where(
            RateVersion.contract_id.in_(self.contracts or [uuid.uuid4()]), RateVersion.status == "DRAFT")).scalars())
        self.drafts = {(r.contract_id, r.service_code) for r in draft_rows}
        self.draft_rates: dict[tuple[uuid.UUID, str], list[RateVersion]] = defaultdict(list)
        if include_drafts:
            for r in draft_rows:
                self.draft_rates[(r.contract_id, r.service_code)].append(r)
        self.adjustments: dict[uuid.UUID, list[RateAdjustment]] = defaultdict(list)
        for a in db.execute(select(RateAdjustment).where(RateAdjustment.contract_id.in_(self.contracts or [uuid.uuid4()]))
                            .order_by(RateAdjustment.sort_order, RateAdjustment.code)).scalars():
            self.adjustments[a.contract_id].append(a)

    def contract_for(self, vendor_id: uuid.UUID, on: date) -> Contract | None:
        """The vendor's contract in force on the date; after a contract's end date with no new contract yet,
        the latest one keeps applying (its rates are carried forward until new ones are entered)."""
        ended = None
        for c in self.contracts.values():
            if c.vendor_id != vendor_id or not c.active or c.valid_from > on:
                continue
            if c.valid_to is None or c.valid_to >= on:
                return c
            if ended is None or c.valid_to > ended.valid_to:
                ended = c
        return ended

    def mtow(self, log: FlightLog) -> int | None:
        """The MTOW typed on the flight, else the MTOW held for its aircraft."""
        return log.mtow_kg or self.aircraft_mtow.get((log.aircraft_reg or "").upper())

    def rate(self, contract_id: uuid.UUID, code: str, on: date, mtow: int | None) -> tuple[RateVersion | None, str | None]:
        def current(rates: list[RateVersion]) -> list[RateVersion]:
            return [r for r in rates if r.effective_from <= on and (r.effective_to is None or r.effective_to >= on)]
        def carried(rates: list[RateVersion]) -> list[RateVersion]:
            """No rate covers the date: the rate(s) that ended last before it, used until a new rate is entered.
            Entering the new rate later (with its from date) re-prices these flights by itself."""
            before = [r for r in rates if r.effective_to is not None and r.effective_to < on]
            last = max((r.effective_to for r in before), default=None)
            return [r for r in before if r.effective_to == last]
        approved = self.rates.get((contract_id, code), [])
        drafts = self.draft_rates.get((contract_id, code), [])
        found = current(approved) or current(drafts)
        if not found:
            found = carried(approved) or carried(drafts)
        if not found:
            return None, ("rate entered but not yet approved" if (contract_id, code) in self.drafts else "no approved rate")
        banded = [r for r in found if r.mtow_from_kg is not None or r.mtow_to_kg is not None]
        if not banded:
            return found[0], None
        if mtow is None:
            return None, "rate depends on MTOW; set the aircraft MTOW under Administration, Aircraft"
        for r in banded:
            if (r.mtow_from_kg or 0) <= mtow <= (r.mtow_to_kg if r.mtow_to_kg is not None else 10 ** 9):
                return r, None
        return None, f"no rate band for MTOW {mtow:,} kg"


QUANTITY_FROM = {"POB_NEPALI": "Nepalese passengers", "POB_FOREIGN": "foreign passengers",
                 "POB_TOTAL": "passengers", "CARGO_KG": "cargo kg",
                 "MTOW_T": "per 1,000 kg of MTOW or part"}


def flight_quantity(rate: RateVersion, log: FlightLog, recorded: Decimal, mtow: int | None = None) -> tuple[Decimal | None, str | None]:
    """The quantity to charge: as recorded, or taken from the flight's passenger counts or cargo weight."""
    src = rate.quantity_from
    if not src:
        return recorded, None
    if src == "MTOW_T":
        mtow = mtow or log.mtow_kg
        if not mtow:
            return None, "charged on the aircraft's MTOW; set this aircraft's MTOW under Administration, Aircraft"
        return Decimal(-(-mtow // 1000)), None
    if src == "CARGO_KG":
        if log.cargo_in_kg is None and log.cargo_out_kg is None:
            return None, "charged per cargo kg; enter the cargo in and out"
        return (log.cargo_in_kg or Decimal(0)) + (log.cargo_out_kg or Decimal(0)), None
    if log.pax_nepali is None or log.pax_foreign is None:
        return None, "charged per passenger by nationality; enter the Nepalese and foreign passengers"
    value = {"POB_NEPALI": log.pax_nepali, "POB_FOREIGN": log.pax_foreign, "POB_TOTAL": log.pax_nepali + log.pax_foreign}[src]
    return Decimal(value), None


def chargeable(rate: RateVersion, quantity: Decimal) -> Decimal:
    q = quantity
    if rate.min_quantity is not None and q < rate.min_quantity:
        q = rate.min_quantity
    if rate.round_up:
        q = q.to_integral_value(rounding=ROUND_CEILING)
    return q


def adjustment_applies(a: RateAdjustment, log: FlightLog) -> bool:
    return a.active and {
        "ALWAYS": True, "CHARTER": log.flight_type == "CHARTER", "VIP": log.flight_type == "VIP",
        "ONE_LEG": bool(log.one_leg_load), "PROMO": bool(getattr(log, "promo_period", False)), "ATB_NO_LOAD": log.atb == "NO_LOAD", "ATB_LOAD": log.atb == "LOAD",
    }.get(a.condition, False)


def _pct(v: Decimal) -> str:
    return f"{v.normalize():f}"


def adjusted_rate(base: Decimal, adjustments: list[RateAdjustment], log: FlightLog) -> tuple[Decimal, list[dict[str, str]], dict[str, Any]]:
    """The handling charge per unit, worked out the way NAC invoices it:
    - the charged rate: base + the surcharges that apply (charter +30%, VVIP +100%), e.g. 2,200 -> 2,860;
    - LESS each discount that applies to every flight, as a percent of the base (2,200 x 10% = 220);
    - LESS the one-leg discount on the base after those discounts (2,200 x 90% x 15% = 297);
    - an air turn back adds its percent of what is left (the applicable rate).
    Returns (amount per unit, the adjustments shown, the parts for the invoice)."""
    applied = [a for a in adjustments if adjustment_applies(a, log)]
    surcharges = [a for a in applied if a.percent > 0 and a.condition in ("ALWAYS", "CHARTER", "VIP")]
    every = [a for a in applied if a.percent < 0 and a.condition in ("ALWAYS", "PROMO")]
    one_leg = [a for a in applied if a.condition == "ONE_LEG"]
    atb = [a for a in applied if a.condition.startswith("ATB")]
    hundred = Decimal(100)
    gross = base * (1 + sum((a.percent for a in surcharges), Decimal(0)) / hundred)
    less: list[dict[str, Any]] = []
    for a in every:
        p = -a.percent
        less.append({"code": a.code, "label": f"{_pct(p)}% discount on basic handling ({base:,.0f}*{_pct(p)}%): {a.label}",
                     "amount": base * p / hundred})
    after = base * (1 + sum((a.percent for a in every), Decimal(0)) / hundred)
    for a in one_leg:
        p = -a.percent
        kept = _pct(100 + sum((x.percent for x in every), Decimal(0)))
        less.append({"code": a.code, "label": f"{_pct(p)}% discount on one-leg flight ({base:,.0f}*{kept}%*{_pct(p)}%)",
                     "amount": after * p / hundred})
    net = gross - sum((x["amount"] for x in less), Decimal(0))
    # ATB: a percent of the applicable handling rate (2,200, or 2,860 for a charter), as a charge of its own
    extra = [{"code": a.code, "label": f"{a.label} ({_pct(a.percent)}% of {gross:,.2f})", "amount": gross * a.percent / hundred}
             for a in atb]
    unit = net + sum((x["amount"] for x in extra), Decimal(0))
    tag = " (VVIP)" if log.flight_type == "VIP" and surcharges else " (CHT FLT)" if log.flight_type == "CHARTER" and surcharges else ""
    shown = [{"label": a.label, "percent": _num(a.percent)} for a in surcharges + every + one_leg + atb]
    parts = {"gross_rate": gross, "tag": tag, "less": less, "extra": extra}
    return unit, shown, parts


def cost_flight(book: RateBook, log: FlightLog) -> dict[str, Any]:
    """Cost of one flight, grouped by contract (one currency each)."""
    groups: dict[uuid.UUID, dict[str, Any]] = {}
    problems: list[dict[str, str]] = []
    pending_percent: list[tuple[Contract, RateVersion, Any, str]] = []

    def group(c: Contract) -> dict[str, Any]:
        if c.id not in groups:
            groups[c.id] = {"contract": c.reference, "vendor": c.vendor.name, "currency": c.currency,
                            "tax_name": c.tax_name, "tax_pct": _num(c.tax_pct), "lines": [], "_amounts": {}}
        return groups[c.id]

    services = sorted((s for s in log.services if not s.not_used and s.quantity > 0),
                      key=lambda s: (book.names[s.service_code].sort_order if s.service_code in book.names else 0, s.service_code))
    for svc in services:
        name = book.names[svc.service_code].name if svc.service_code in book.names else svc.service_code
        typed = svc.amount_override
        contract = book.contract_for(svc.vendor_id, log.operating_date)
        if contract is None:
            problems.append({"service": name, "problem": "no contract in force for this service"})
            continue
        g_line = {"service_code": svc.service_code, "service": name, "quantity": _num(svc.quantity),
                  "chargeable": _num(svc.quantity), "basis": "UNIT", "rate": None, "band": "", "draft": False,
                  "adjustments": [], "typed": typed is not None, "worked_out": None}

        def typed_line(note: str) -> None:
            g = group(contract)
            amount = typed.quantize(CENT, rounding=ROUND_HALF_UP)
            g["lines"].append({**g_line, "band": note, "amount": _money(amount)})
            g["_amounts"][svc.service_code] = amount

        rate, why = book.rate(contract.id, svc.service_code, log.operating_date, book.mtow(log))
        if rate is None or rate.on_quotation:
            if typed is not None:
                typed_line("amount typed by the station")
            else:
                problems.append({"service": name, "problem": why or "charged on quotation; no fixed rate"})
            continue
        g_line["draft"] = rate.status == "DRAFT"
        # The last rate is carried forward past its end date until a new rate is entered.
        g_line["carried_from"] = rate.effective_to.isoformat() if rate.effective_to and rate.effective_to < log.operating_date else ""
        if rate.basis == "PERCENT":
            if svc.service_code in VAT_CODES:     # logged with a passenger count before it was worked out: once
                svc = SimpleNamespace(service_code=svc.service_code, quantity=Decimal(1), amount_override=svc.amount_override)
            pending_percent.append((contract, rate, svc, name))
            continue
        base_q, why = flight_quantity(rate, log, svc.quantity, book.mtow(log))
        if base_q is None:
            if typed is not None:
                typed_line("amount typed by the station")
            else:
                problems.append({"service": name, "problem": why})
            continue
        q = chargeable(rate, base_q) if base_q > 0 else Decimal(0)
        unit = rate.unit_rate
        st = book.names.get(svc.service_code)
        if st is not None and st.adjustable:
            unit, g_line["adjustments"], parts = adjusted_rate(rate.unit_rate, book.adjustments.get(contract.id, []), log)
            g_line["parts"] = {"gross_rate": _money(parts["gross_rate"]), "tag": parts["tag"],
                               "less": [{**x, "amount": _money(x["amount"])} for x in parts["less"]],
                               "extra": [{**x, "amount": _money(x["amount"])} for x in parts["extra"]]}
        worked_out = (unit * q).quantize(CENT, rounding=ROUND_HALF_UP)
        amount = typed.quantize(CENT, rounding=ROUND_HALF_UP) if typed is not None else worked_out
        g = group(contract)
        band = ""
        if rate.mtow_from_kg is not None or rate.mtow_to_kg is not None:
            band = f"MTOW {rate.mtow_from_kg or 0:,}–{rate.mtow_to_kg:,} kg" if rate.mtow_to_kg else f"MTOW from {rate.mtow_from_kg:,} kg"
        if rate.quantity_from:
            band = ", ".join(x for x in (band, QUANTITY_FROM[rate.quantity_from]) if x)
        g["lines"].append({**g_line, "quantity": _num(base_q), "chargeable": _num(q), "rate": _num(rate.unit_rate),
                           "unit_price": _money(unit), "band": band, "amount": _money(amount),
                           "worked_out": _money(worked_out)})
        g["_amounts"][svc.service_code] = amount
    # VAT not logged on the flight is added by itself where its contract has it and a charge it is levied on is there.
    logged = {s.service_code for s in log.services}
    for g_contract in {book.contract_for(s.vendor_id, log.operating_date) for s in services} - {None}:
        for code in VAT_CODES:
            if code in logged:
                continue
            rate, _ = book.rate(g_contract.id, code, log.operating_date, None)
            if rate is None or rate.basis != "PERCENT":
                continue
            if not any(c.strip() in groups.get(g_contract.id, {}).get("_amounts", {}) for c in rate.percent_of.split(",")):
                continue
            name = book.names[code].name if code in book.names else code
            pending_percent.append((g_contract, rate, SimpleNamespace(service_code=code, quantity=Decimal(1), amount_override=None), name))
    # Percentage lines after the unit lines, in service order, so "everything before it" is well defined.
    for contract, rate, svc, name in pending_percent:
        g = group(contract)
        codes = [c.strip() for c in rate.percent_of.split(",") if c.strip()]
        base = sum((g["_amounts"][c] for c in codes if c in g["_amounts"]), Decimal(0)) if codes \
            else sum(g["_amounts"].values(), Decimal(0))
        worked_out = (base * rate.percent / Decimal(100) * svc.quantity).quantize(CENT, rounding=ROUND_HALF_UP)
        typed = svc.amount_override
        amount = typed.quantize(CENT, rounding=ROUND_HALF_UP) if typed is not None else worked_out
        of = ", ".join(book.names[c].name if c in book.names else c for c in codes) if codes else "all charges above"
        g["lines"].append({"service_code": svc.service_code, "service": name, "quantity": _num(svc.quantity),
                           "chargeable": _num(svc.quantity), "basis": "PERCENT", "rate": _num(rate.percent),
                           "of": of, "base": _money(base), "band": "", "amount": _money(amount),
                           "worked_out": _money(worked_out), "typed": typed is not None,
                           "draft": rate.status == "DRAFT", "adjustments": [], "vat": svc.service_code in VAT_CODES,
                           "carried_from": rate.effective_to.isoformat() if rate.effective_to and rate.effective_to < log.operating_date else ""})
        g["_amounts"][svc.service_code] = amount
    out = []
    for g in groups.values():
        amounts = g.pop("_amounts")
        subtotal = sum(amounts.values(), Decimal(0))
        vat = sum((a for c, a in amounts.items() if c in VAT_CODES), Decimal(0))
        tax = (subtotal * Decimal(g["tax_pct"]) / Decimal(100)).quantize(CENT, rounding=ROUND_HALF_UP) if g["tax_pct"] else Decimal(0)
        out.append({**g, "subtotal": _money(subtotal), "tax": _money(tax), "total": _money(subtotal + tax),
                    "gross": _money(subtotal - vat), "vat": _money(vat)})
    drafts = any(line.get("draft") for g in out for line in g["lines"])
    carried = any(line.get("carried_from") for g in out for line in g["lines"])
    return {"flight_id": str(log.id) if log.id else None, "complete": not problems, "by_contract": out,
            "problems": problems, "uses_draft_rates": drafts, "uses_carried_rates": carried}


def total_label(cost: dict[str, Any]) -> str:
    """'USD 2,640.00' (several currencies joined), or '' when nothing could be priced."""
    sums: dict[str, Decimal] = defaultdict(Decimal)
    for g in cost["by_contract"]:
        sums[g["currency"]] += Decimal(g["total"])
    return " + ".join(f"{cur} {amt:,.2f}" for cur, amt in sums.items())
