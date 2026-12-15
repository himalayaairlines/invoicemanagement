"""The expected charges for one or more flights, laid out like the handling agent's invoice:
the basic handling categories, cargo, extra services, sub total A, LESS the discounts, sub total B,
taxable amount, tax and total, with the total in words. Built from the same costing as everywhere
else, so the figures match the service sheet and the cost reports."""
from __future__ import annotations

import io
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.orm import Session

from ..models import FlightLog, Station
from . import costing
from ..agreements.nac_sgha import BASIC_ORDER
from .flights import station_services

# On the invoice the weight categories run from the lightest up; the A319/A320 one sits in its place.
INVOICE_ORDER = list(BASIC_ORDER)

CENT = Decimal("0.01")


def _q(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def _unit_word(unit: str, adjustable: bool) -> str:
    if adjustable:
        return "FLIGHTS"
    if "1,000 kg" in unit.lower():
        return "1,000 KG"
    return "KG(S)" if "kg" in unit.lower() else "UNIT"


def _qty(v: str) -> str:
    q = Decimal(v)
    text = f"{q:,f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _section(category: str) -> str:
    text = category.replace(" (NAC invoice)", "").replace(" (QAS)", "").replace(" (POS)", "").strip()
    if text.startswith("Airport invoice: "):
        text = text[len("Airport invoice: "):].capitalize()
    return text or "Other services"


KIND_ORDER = {"AIRPORT": 0, "GROUND_HANDLING": 1}
KIND_LABEL = {"AIRPORT": "Airport invoice", "GROUND_HANDLING": "Ground handling invoice"}


@dataclass
class _Line:
    sort: tuple
    section: str
    label: str
    unit: str
    rate: Decimal | None
    qty: Decimal = Decimal(0)
    amount: Decimal = Decimal(0)


@dataclass
class _Invoice:
    contract: str
    vendor: str
    currency: str
    tax_name: str
    tax_pct: Decimal | None
    lines: dict[tuple, _Line] = field(default_factory=dict)
    less: dict[tuple, _Line] = field(default_factory=dict)


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _words(n: int) -> str:
    if n == 0:
        return "Zero"
    parts = []
    for size, name in ((10**9, "Billion"), (10**6, "Million"), (1000, "Thousand"), (1, "")):
        chunk, n = divmod(n, size)
        if not chunk:
            continue
        h, rest = divmod(chunk, 100)
        words = [f"{_ONES[h]} Hundred"] if h else []
        if rest:
            words.append(_ONES[rest] if rest < 20 else f"{_TENS[rest // 10]} {_ONES[rest % 10]}".strip())
        parts.append(" ".join(words) + (f" {name}" if name else ""))
    return " ".join(parts)


def amount_in_words(currency: str, amount: Decimal) -> str:
    whole, cents = divmod(int(_q(amount) * 100), 100)
    text = f"{currency} {_words(whole)}"
    if cents:
        text += f" and Cent {_words(cents)}"
    return text + " Only"


def build(db: Session, station: Station, logs: list[FlightLog], include_drafts: bool = True) -> dict[str, Any]:
    if not logs:
        return {"invoices": [], "flights": 0}
    days = [l.operating_date for l in logs]
    book = costing.RateBook(db, station.id, min(days), max(days), include_drafts=include_drafts)
    services = station_services(db, station.id, min(max(days), date.today()))
    info = {s["code"]: s for s in services}
    order = {s["code"]: i for i, s in enumerate(services)}
    invoices: dict[str, _Invoice] = {}
    problems: list[str] = []
    drafts = carried = False

    def inv(group: dict[str, Any]) -> _Invoice:
        if group["contract"] not in invoices:
            invoices[group["contract"]] = _Invoice(group["contract"], group["vendor"], group["currency"],
                                                   group.get("tax_name") or "", Decimal(group["tax_pct"]) if group.get("tax_pct") else None)
        return invoices[group["contract"]]

    def line(target: _Invoice, code: str, tag: str, rate: Decimal | None, label: str | None = None) -> _Line:
        key = (code, tag, rate)
        if key not in target.lines:
            s = info.get(code, {})
            pos = INVOICE_ORDER.index(code) if code in INVOICE_ORDER else order.get(code, 9999)
            target.lines[key] = _Line(sort=(pos, tag), section=_section(s.get("category", "")),
                                      label=(label or s.get("name", code)) + tag,
                                      unit=_unit_word(s.get("unit", ""), bool(s.get("adjustable"))), rate=rate)
        return target.lines[key]

    # The template lists the basic handling categories and the services already on every flight, even at 0.
    for s in services:
        if s["adjustable"] or s["preselected"]:
            target = invoices.get(s["contract"]) or inv({"contract": s["contract"], "vendor": s["vendor"],
                                                         "currency": s["currency"], "tax_name": "", "tax_pct": None})
            if s.get("rate_bands"):      # a rate by aircraft weight: the rate of each aircraft in these flights
                weights = {book.mtow(log) for log in logs} - {None}
                rates = {Decimal(b["rate"]) for b in s["rate_bands"] for w in weights if (b["from"] or 0) <= w <= (b["to"] or 10 ** 9)}
                for rate in sorted(rates):
                    line(target, s["code"], "", rate)
                continue
            line(target, s["code"], "", Decimal(s["rate"]) if s["basis"] == "UNIT" else None)

    for log in logs:
        cost = costing.cost_flight(book, log)
        drafts = drafts or cost["uses_draft_rates"]
        carried = carried or cost.get("uses_carried_rates", False)
        problems += [f"{log.flight_number} {log.operating_date:%d %b}: {p['service']}: {p['problem']}" for p in cost["problems"]]
        for g in cost["by_contract"]:
            target = inv(g)
            target.tax_name, target.tax_pct = g.get("tax_name") or "", Decimal(g["tax_pct"]) if g.get("tax_pct") else None
            for l in g["lines"]:
                code, q = l["service_code"], Decimal(l["chargeable"])
                parts = l.get("parts")
                if parts and not l.get("typed"):
                    gross = Decimal(parts["gross_rate"])
                    x = line(target, code, parts["tag"], gross if parts["tag"] else Decimal(l["rate"]))
                    x.qty += q
                    x.amount += gross * q
                    for d in parts["less"]:
                        key = ("less", d["label"])
                        if key not in target.less:
                            target.less[key] = _Line((len(target.less),), "LESS", d["label"], "FLIGHTS", -Decimal(d["amount"]))
                        target.less[key].qty += q
                        target.less[key].amount -= Decimal(d["amount"]) * q
                    for e in parts["extra"]:
                        y = line(target, code + ":" + e["code"], "", Decimal(e["amount"]), e["label"])
                        y.section, y.sort = _section(info.get(code, {}).get("category", "")), (order.get(code, 9999), "~")
                        y.qty += q
                        y.amount += Decimal(e["amount"]) * q
                else:
                    rate = Decimal(l["rate"]) if l.get("rate") and l["basis"] == "UNIT" and not l.get("typed") else None
                    x = line(target, code, " (amount typed)" if l.get("typed") else "", rate)
                    x.qty += q
                    x.amount += Decimal(l["amount"])

    out = []
    kinds = {c.reference: c.invoice_kind for c in book.contracts.values()}
    # A station with two invoices (Doha): the airport invoice first, then the ground handling invoice.
    for target in sorted(invoices.values(), key=lambda t: KIND_ORDER.get(kinds.get(t.contract, ""), 2)):
        kind = kinds.get(target.contract, "")
        sections: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for x in sorted(target.lines.values(), key=lambda v: v.sort):
            sections[x.section].append({"label": x.label, "qty": f"{x.qty.normalize():f}", "unit": x.unit,
                                        "rate": None if x.rate is None else f"{x.rate:.2f}", "amount": f"{_q(x.amount):.2f}"})
        sub_a = sum((x.amount for x in target.lines.values()), Decimal(0))
        less = [{"label": x.label, "qty": f"{x.qty.normalize():f}", "unit": x.unit, "rate": f"{x.rate:.2f}",
                 "amount": f"{_q(x.amount):.2f}"} for x in sorted(target.less.values(), key=lambda v: v.sort)]
        sub_b = sum((x.amount for x in target.less.values()), Decimal(0))
        taxable = _q(sub_a) + _q(sub_b)
        tax = _q(taxable * target.tax_pct / 100) if target.tax_pct else Decimal(0)
        total = taxable + tax
        out.append({"contract": target.contract, "vendor": target.vendor, "currency": target.currency, "invoice_kind": kind,
                    "title": f"{KIND_LABEL[kind]}: {target.vendor}" if kind else "",
                    "sections": [{"title": t, "lines": ls} for t, ls in sections.items()],
                    "subtotal_a": f"{_q(sub_a):.2f}", "less": less, "subtotal_b": f"{_q(sub_b):.2f}",
                    "taxable": f"{taxable:.2f}", "tax_name": target.tax_name or "Tax",
                    "tax_pct": None if target.tax_pct is None else f"{target.tax_pct.normalize():f}",
                    "tax": f"{tax:.2f}", "total": f"{total:.2f}", "total_words": amount_in_words(target.currency, total)})
    first, last = min(days), max(days)
    return {"station": station.code, "station_name": station.name, "flights": len(logs),
            "period": f"{first:%d %b %Y}" + ("" if first == last else f" - {last:%d %b %Y}"),
            "flight_list": [f"{l.flight_number} {l.operating_date:%d %b} {l.route_from}-{l.route_to}" for l in logs],
            "uses_draft_rates": drafts, "uses_carried_rates": carried, "problems": problems, "invoices": out}


def pdf(data: dict[str, Any]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=8, leading=10)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"Ground handling charges {data['station']} {data['period']}")
    story: list[Any] = []

    def money(v: str) -> str:
        d = Decimal(v)
        if d == 0:
            return "-"
        return f"({-d:,.2f})" if d < 0 else f"{d:,.2f}"

    for invoice in data["invoices"] or [None]:
        what = "Airport charges" if invoice and invoice.get("invoice_kind") == "AIRPORT" else "Ground handling charges"
        story.append(Paragraph(f"{what} as per contract, {data['station']} {data['station_name']}", styles["Title"]))
        if invoice is None:
            story.append(Paragraph("No charges.", styles["BodyText"]))
            continue
        story.append(Paragraph(f"{invoice['vendor']}, contract {invoice['contract']}. Period: {data['period']}. "
                               f"Flights: {data['flights']}.", styles["BodyText"]))
        story.append(Paragraph("Worked out from the station flight log and the contract rates; for checking the "
                               + ("airport's invoice." if invoice.get("invoice_kind") == "AIRPORT" else "handling agent's invoice.") + (" Includes rates not yet approved (draft)." if data["uses_draft_rates"] else ""), small))
        story.append(Spacer(1, 4 * mm))
        cur = invoice["currency"]
        rows: list[list[Any]] = [["PARTICULARS", "QTY", "UNIT", "", "", "RATE", f"AMOUNT IN {cur}"]]
        style = [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8), ("FONT", (0, 1), (-1, -1), "Helvetica", 8),
                 ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d9d9d9")), ("BOX", (0, 0), (-1, -1), 0.6, colors.black),
                 ("LINEBEFORE", (6, 0), (6, -1), 0.6, colors.black), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                 ("ALIGN", (5, 0), (6, -1), "RIGHT"), ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]

        def bold_row(text: str, amount: str = "", underline: bool = False) -> None:
            rows.append([text, "", "", "", "", "", amount])
            style.append(("FONT", (0, len(rows) - 1), (-1, len(rows) - 1), "Helvetica-Bold", 8))
            if underline:
                style.append(("LINEABOVE", (6, len(rows) - 1), (6, len(rows) - 1), 0.6, colors.black))

        for sec in invoice["sections"]:
            bold_row(sec["title"])
            for l in sec["lines"]:
                rows.append([Paragraph(l["label"], small), _qty(l["qty"]), l["unit"], "@", cur,
                             "" if l["rate"] is None else f"{Decimal(l['rate']):,.2f}", money(l["amount"])])
        rows.append(["", "", "", "", "", "SUB TOTAL A", money(invoice["subtotal_a"])])
        style.append(("FONT", (5, len(rows) - 1), (6, len(rows) - 1), "Helvetica-Bold", 8))
        style.append(("LINEABOVE", (6, len(rows) - 1), (6, len(rows) - 1), 0.6, colors.black))
        if invoice["less"]:
            bold_row("LESS:")
            for l in invoice["less"]:
                rows.append([Paragraph(l["label"], small), l["qty"], l["unit"], "@", cur, f"{Decimal(l['rate']):,.2f}", money(l["amount"])])
            rows.append(["", "", "", "", "", "SUB TOTAL B", money(invoice["subtotal_b"])])
            style.append(("FONT", (5, len(rows) - 1), (6, len(rows) - 1), "Helvetica-Bold", 8))
        rows.append([Paragraph(f"<b>Amount in words:</b> {invoice['total_words']}", small), "", "", "", "", "Taxable amount", money(invoice["taxable"])])
        tax_label = f"Add {invoice['tax_pct']}% {invoice['tax_name']}" if invoice["tax_pct"] else "Tax"
        rows.append(["", "", "", "", "", tax_label, money(invoice["tax"])])
        rows.append(["", "", "", "", "", "Total amount", f"{Decimal(invoice['total']):,.2f}"])
        n = len(rows)
        style += [("SPAN", (0, n - 3), (4, n - 1)), ("VALIGN", (0, n - 3), (0, n - 1), "TOP"),
                  ("LINEABOVE", (0, n - 3), (-1, n - 3), 0.6, colors.black), ("GRID", (5, n - 3), (6, n - 1), 0.6, colors.black),
                  ("FONT", (5, n - 3), (6, n - 1), "Helvetica-Bold", 8)]
        table = Table(rows, colWidths=[78 * mm, 16 * mm, 16 * mm, 6 * mm, 10 * mm, 25 * mm, 30 * mm], repeatRows=1)
        table.setStyle(TableStyle(style))
        story.append(table)
        if data["flights"] > 1:
            story.append(Spacer(1, 3 * mm))
            story.append(Paragraph("Flights: " + "; ".join(data["flight_list"]), small))
        if data["problems"]:
            story.append(Paragraph("Not priced: " + "; ".join(data["problems"]), small))
        story.append(Spacer(1, 8 * mm))
    doc.build(story)
    return buf.getvalue()
