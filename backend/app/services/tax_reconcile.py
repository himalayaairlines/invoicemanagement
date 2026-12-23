"""Dhaka tax invoice verification: the monthly CAAB tax invoice checked against what the flights should have paid.

For each Dhaka-Kathmandu departure the passengers liable to each tax are worked out from H9's reports (the POB report
and the transit report) where they are imported, else from the station's entries:
- SAARC (point-to-point, DAC-KTM only) passengers = POB - connecting: OW and FATT at the SAARC rates;
- connecting passengers (onward from KTM to the Middle East): OW Asia and FATT area 2;
- every departing passenger (the POB): BD, P7, P8 and their E5 VAT.
Infants are not head-counted at Dhaka: they are not in the POB and pay none of these taxes.
Each is priced at the rate held in the CAAB agreements for the flight date (Rates and costs, so the rates stay
configurable). The invoice is imported (one row per tax code, or per flight and tax code) and compared: expected vs
invoiced passengers and amounts, and the financial variance.
"""
from __future__ import annotations

import io
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..models import AuditLog, DiscrepancyReview, Station, TaxInvoice, TransitImport, User
from . import transit_check
from .flights import station_services

# (code, label, who pays it)
TAX_LINES = [
    ("CAAB_OW", "OW travel tax, SAARC (point-to-point)", "saarc"),
    ("CAAB_FATT", "FATT area 3, SAARC (point-to-point)", "saarc"),
    ("CAAB_OW_ASIA", "OW travel tax, Asia other than SAARC (connecting)", "connecting"),
    ("CAAB_FATT_AREA2", "FATT area 2 (connecting)", "connecting"),
    ("CAAB_BD", "BD embarkation fee", "adults"),
    ("CAAB_E5_BD", "E5 VAT on BD", "vat"),
    ("CAAB_P7", "P7 airport development fee, SAARC", "saarc_fee"),
    ("CAAB_P7_NS", "P7 airport development fee, outside SAARC", "connecting"),
    ("CAAB_P8", "P8 passenger security fee, SAARC", "saarc_fee"),
    ("CAAB_P8_NS", "P8 passenger security fee, outside SAARC", "connecting"),
    ("CAAB_E5_P7", "E5 VAT on P7", "vat"),
    ("CAAB_E5_P8", "E5 VAT on P8", "vat"),
]
LABELS = {c: l for c, l, _ in TAX_LINES}
BASIS = {c: b for c, _, b in TAX_LINES}
BASIS_TEXT = {"saarc": "Non-transit (SAARC) pax: POB - transit", "connecting": "Transit pax (outside SAARC)",
              "adults": "All departing passengers (POB)", "pob": "All departing passengers (POB)",
              "saarc_fee": "Non-transit (SAARC) pax and infants: CAAB charges infants P7/P8",
              "vat": "15% of the fees above, on the same passengers"}
# E5 VAT is a percentage of other taxes: expected on their passengers, at the percentage of their amounts.
VAT_OF = {"CAAB_E5_BD": ("CAAB_BD",), "CAAB_E5_P7": ("CAAB_P7", "CAAB_P7_NS"), "CAAB_E5_P8": ("CAAB_P8", "CAAB_P8_NS")}
# What each CAAB document bills: the taxes it covers are compared; the others wait for their own document.
DOC_CODES = {"EMB": {"CAAB_BD", "CAAB_E5_BD"}, "P7P8": {"CAAB_P7", "CAAB_P7_NS", "CAAB_P8", "CAAB_P8_NS", "CAAB_E5_P7", "CAAB_E5_P8"},
             "OW": {"CAAB_OW", "CAAB_OW_ASIA", "CAAB_OW_WORLD"}, "FATT": {"CAAB_FATT", "CAAB_FATT_AREA2", "CAAB_FATT_AREA1"}}
STATUSES = ("OPEN", "INVESTIGATING", "RESOLVED", "ACCEPTED", "DELETED")
CLOSED = ("RESOLVED", "ACCEPTED", "DELETED")     # off the open list and Home; a deleted one can be put back


class InvoiceError(ValueError):
    pass


def _dec(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v))
    s = re.sub(r"[^\d.\-]", "", str(v).replace(",", ""))
    try:
        return Decimal(s) if s not in ("", "-", ".") else None
    except InvalidOperation:
        return None


def _money(d: Decimal) -> str:
    return f"{d.quantize(Decimal('0.01')):f}"


# ---------------------------------------------------------------------------------------------------- the invoice

def map_code(text: str, rate: Decimal | None = None) -> str | None:
    """The CAAB tax line an invoice row stands for, from its code/description (and rate where the text is not enough)."""
    t = " " + re.sub(r"[^A-Z0-9]+", " ", text.upper()) + " "
    if "CAAB_" in text.upper():
        code = text.upper().strip()
        return code if code in LABELS else None
    r = rate
    if " P7 " in t and " E5 " not in t and "VAT" not in t:
        return "CAAB_P7"
    if " P8 " in t and " E5 " not in t and "VAT" not in t:
        return "CAAB_P8"
    if " E5 " in t or "VAT" in t:
        if " P7 " in t or "DEVELOPMENT" in t or r == Decimal("0.75"):
            return "CAAB_E5_P7"
        if " P8 " in t or "SECURITY" in t or r == Decimal("0.9"):
            return "CAAB_E5_P8"
        return "CAAB_E5_BD"
    if " BD " in t or "EMBARKATION" in t:
        return "CAAB_BD"
    if "DEVELOPMENT" in t:
        return "CAAB_P7"
    if "SECURITY" in t:
        return "CAAB_P8"
    connecting = any(w in t for w in (" ASIA", "NON SAARC", "OUTSIDE", "OTHER THAN SAARC", "CONNECT", "TRANSIT", "MIDDLE EAST"))
    if " FATT " in t or " UT " in t or "TRAVEL TAX" in t and " OW " not in t:
        if connecting or "AREA 2" in t or "AREA2" in t or r == Decimal("4000"):
            return "CAAB_FATT_AREA2"
        return "CAAB_FATT"
    if " OW " in t:
        if connecting or r in (Decimal("2000"), Decimal("2500")):
            return "CAAB_OW_ASIA"
        return "CAAB_OW"
    return None


def _find(head: dict[int, str], *words: str) -> int | None:
    for col, v in head.items():
        if any(w in v for w in words):
            return col
    return None


def parse_invoice(data: bytes, month: date) -> tuple[str, list[dict], list[str]]:
    """(invoice number, rows, warnings) of a CAAB tax invoice workbook.

    The invoice needs a header row with a tax column (TAX / CODE / DESCRIPTION / PARTICULARS), a passengers column
    (PAX / PASSENGER / QTY / NOS) and an amount column (AMOUNT / TOTAL). DATE, FLIGHT, RATE and CURRENCY columns are
    read when present; with DATE and FLIGHT the invoice is compared flight by flight as well."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception:
        raise InvoiceError("The file could not be read. Save it as .xlsx and try again.") from None
    invoice_no = ""
    for ws in wb.worksheets:
        grid = list(ws.iter_rows(values_only=True))
        for r in grid[:15]:
            for i, v in enumerate(r):
                if isinstance(v, str) and re.search(r"INVOICE\s*(NO|NUMBER|#)", v.upper()):
                    m = re.search(r"(?:NO|NUMBER|#)\.?\s*[:\-]?\s*(\S.*)$", v.strip(), re.I)
                    if m and m.group(1).strip():
                        invoice_no = m.group(1).strip()[:60]
                    else:
                        nxt = next((x for x in r[i + 1:] if x not in (None, "")), None)
                        invoice_no = str(nxt or "").strip()[:60]
        for hi, r in enumerate(grid):
            head = {i: str(v).strip().upper() for i, v in enumerate(r) if isinstance(v, str) and v.strip()}
            code_col = _find(head, "TAX CODE", "CODE") if _find(head, "TAX CODE", "CODE") is not None else _find(head, "TAX", "DESCRIPTION", "PARTICULAR")
            pax_col = _find(head, "PAX", "PASSENGER", "QTY", "QUANTITY", "NOS")
            amt_col = _find(head, "AMOUNT", "TOTAL")
            if code_col is None or pax_col is None or amt_col is None or amt_col == code_col:
                continue
            desc_col = _find({k: v for k, v in head.items() if k != code_col}, "DESCRIPTION", "PARTICULAR", "APPLICABLE")
            rate_col = _find(head, "RATE")
            cur_col = _find(head, "CURRENCY", "CUR")
            date_col = _find(head, "DATE")
            flt_col = _find(head, "FLIGHT", "FLT")
            rows: list[dict] = []
            warnings: list[str] = []
            for n, row in enumerate(grid[hi + 1:], start=hi + 2):
                cells = list(row) + [None] * 20
                text = " ".join(str(cells[c]) for c in (code_col, desc_col) if c is not None and cells[c] not in (None, ""))
                if not text.strip():
                    continue
                if re.match(r"\s*(GRAND\s+)?TOTAL", text, re.I) or re.match(r"\s*(SUB\s*TOTAL|VAT\s+TOTAL)", text, re.I):
                    continue
                pax, amount, rate = _dec(cells[pax_col]), _dec(cells[amt_col]), _dec(cells[rate_col]) if rate_col is not None else None
                if pax is None and amount is None:
                    continue
                code = map_code(text, rate)
                cur = str(cells[cur_col] or "").strip().upper()[:3] if cur_col is not None else ""
                entry: dict[str, Any] = {"code": code, "text": text.strip()[:120], "pax": int(pax or 0),
                                         "amount": _money(amount or Decimal(0)), "rate": None if rate is None else f"{rate.normalize():f}",
                                         "currency": cur or ("USD" if code in ("CAAB_P7", "CAAB_P8", "CAAB_E5_P7", "CAAB_E5_P8") else "BDT")}
                if date_col is not None and flt_col is not None:
                    d = cells[date_col]
                    if isinstance(d, datetime):
                        d = d.date()
                    if isinstance(d, date):
                        if (d.year, d.month) != (month.year, month.month):
                            warnings.append(f"Row {n}: {d:%d %b %Y} is not in {month:%B %Y}: left out")
                            continue
                        entry["date"] = d.isoformat()
                        entry["flight"] = re.sub(r"\s", "", str(cells[flt_col] or "")).upper()
                if code is None:
                    warnings.append(f"Row {n}: '{text.strip()[:60]}' is not a known CAAB tax: shown under 'Not matched'")
                if rate is not None and pax is not None and amount is not None and (rate * pax - amount).copy_abs() > Decimal("0.05"):
                    warnings.append(f"Row {n}: {int(pax)} x {rate.normalize():f} = {_money(rate * pax)}, but the amount billed is {_money(amount)}")
                rows.append(entry)
            if rows:
                return invoice_no, rows, warnings
    raise InvoiceError("No invoice lines were found. The invoice needs a header row with the tax (TAX CODE or DESCRIPTION), "
                       "the passengers (PAX) and the amount (AMOUNT). Download the template to see the layout.")


def template(month: date) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "CAAB invoice"
    ws.append(["CAAB tax invoice, Dhaka (DAC)"])
    ws.append(["Invoice No:", ""])
    ws.append(["Month:", f"{month:%B %Y}"])
    ws.append([])
    ws.append(["Date", "Flight", "Tax code", "Description", "Passengers", "Rate", "Amount", "Currency"])
    for c, label, _ in TAX_LINES:
        cur = "USD" if c in ("CAAB_P7", "CAAB_P8", "CAAB_E5_P7", "CAAB_E5_P8") else "BDT"
        ws.append([None, None, c, label, None, None, None, cur])
    ws.append([])
    ws.append(["Date and Flight are optional: leave them blank for one line per tax for the month, or fill them for one line per flight and tax."])
    ws["A1"].font = Font(bold=True, size=13)
    for cell in ws[5]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3A5F")
    for i, w in enumerate([12, 10, 18, 46, 12, 10, 14, 10], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ------------------------------------------------------------------------------------------------ the reconciliation

def _rates(db: Session, station: Station, day: date, cache: dict) -> dict[str, tuple[Decimal, str]]:
    if day not in cache:
        offered = {s["code"]: s for s in station_services(db, station.id, day) if s["code"] in LABELS}
        out = {c: (Decimal(s["rate"]), s["currency"]) for c, s in offered.items() if s["basis"] == "UNIT"}
        for c, s in offered.items():
            if s["basis"] == "PERCENT" and s["percent"] and c in VAT_OF:
                out[c] = (Decimal(s["percent"]), s["currency"], "PERCENT")      # a percentage of its taxes' amounts
        cache[day] = out
    return cache[day]


def reconcile(db: Session, station: Station, month: date, check: dict) -> dict:
    """Expected passengers and tax per CAAB tax line for the month, against the imported invoice."""
    cache: dict = {}
    exp_pax: dict[str, int] = defaultdict(int)
    exp_amt: dict[str, Decimal] = defaultdict(Decimal)
    logged: dict[str, int] = defaultdict(int)
    rates: dict[str, set[str]] = defaultdict(set)
    currency: dict[str, str] = {}
    per_flight: dict[tuple[str, str], dict[str, int]] = {}
    by_flight: list[dict] = []
    used_transit_days: set[str] = set()
    sources = {"pob": 0, "transit": 0}
    for f in check["flights"]:
        e, r = f["entered"], f["report"]
        pob = r["pob"] if r["pob"] is not None else e["pob"]
        sources["pob"] += r["pob"] is not None
        if r["transit"] is not None:
            # The transit report is by date: with two departures on one date, it is counted once.
            conn = 0 if f["date"] in used_transit_days else r["transit"]
            used_transit_days.add(f["date"])
            sources["transit"] += 1
        else:
            conn = e["transit"] or 0
        if pob is None:
            continue
        # Infants are not head-counted: the POB is without them. They pay none of the taxes but P7 and P8 (CAAB counts
        # them among the fee-paying SAARC passengers).
        infant = e.get("infant") or 0
        liable = {"saarc": max(0, pob - conn), "connecting": conn, "adults": pob, "pob": pob, "saarc_fee": max(0, pob - conn) + infant}
        day = date.fromisoformat(f["date"])
        r_today = _rates(db, station, day, cache)
        counts = {}
        taxes = {}
        amounts: dict[str, Decimal] = {}
        for code, _, basis in TAX_LINES:
            bases = VAT_OF.get(code)
            n = sum(counts.get(b, 0) for b in bases) if bases else liable[basis]
            counts[code] = n
            exp_pax[code] += n
            # E5 is worked out on the flight (on the BD/P7/P8 passengers): those passengers count here.
            got = sum(f.get("lines", {}).get(b, 0) for b in bases) if bases else f.get("lines", {}).get(code, 0)
            logged[code] += got
            amount = None
            if code in r_today:
                rate, cur = r_today[code][:2]
                value = (sum(amounts.get(b, Decimal(0)) for b in bases) * rate / 100).quantize(Decimal("0.01")) \
                    if len(r_today[code]) == 3 else rate * n
                amounts[code] = value
                exp_amt[code] += value
                rates[code].add(f"{rate.normalize():f}%" if len(r_today[code]) == 3 else f"{rate.normalize():f}")
                currency[code] = cur
                amount = _money(value)
            taxes[code] = {"expected": n, "logged": got, "variance": got - n, "amount": amount, "invoiced": None}
        per_flight[(f["date"], transit_check._flight_key(f["flight"]))] = {"flight": f["flight"], "counts": counts,
                                                                           "flight_log_id": f["flight_log_id"]}
        by_flight.append({"date": f["date"], "flight": f["flight"], "flight_log_id": f["flight_log_id"], "pob": pob, "transit": conn,
                          "non_transit": max(0, pob - conn), "pob_from": "H9" if r["pob"] is not None else "entered",
                          "transit_from": "H9" if r["transit"] is not None else "entered",
                          "entered_pob": e["pob"], "entered_transit": e["transit"], "taxes": taxes})

    docs = db.execute(select(TaxInvoice).where(TaxInvoice.station_id == station.id, TaxInvoice.month == month)
                      .order_by(TaxInvoice.kind)).scalars().all()
    inv = docs[0] if docs else None
    covered: set[str] = set()
    for doc in docs:
        covered |= DOC_CODES.get(doc.kind) or {r["code"] for r in doc.rows if r.get("code")}
    inv_pax: dict[str, int] = defaultdict(int)
    inv_amt: dict[str, Decimal] = defaultdict(Decimal)
    unmatched: list[dict] = []
    to_check: list[dict] = []
    inv_flights: dict[tuple[str, str, str], int] = defaultdict(int)
    for row in (r for doc in docs for r in doc.rows):
        if row.get("check"):
            to_check.append(row)
        if row["code"] is None:
            unmatched.append(row)
            continue
        inv_pax[row["code"]] += row["pax"]
        inv_amt[row["code"]] += Decimal(row["amount"])
        currency.setdefault(row["code"], row["currency"])
        if row.get("date") and row.get("flight"):
            inv_flights[(row["date"], transit_check._flight_key(row["flight"]), row["code"])] += row["pax"]

    if inv_flights:      # an invoice by flight: its passengers per flight and tax
        for bf in by_flight:
            k = transit_check._flight_key(bf["flight"])
            for code, t in bf["taxes"].items():
                if code in covered and code not in VAT_OF:
                    t["invoiced"] = inv_flights.get((bf["date"], k, code), 0)
    lines = []
    totals: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"expected": Decimal(0), "invoiced": Decimal(0), "expected_billed": Decimal(0)})
    for code, label, basis in TAX_LINES:
        cur = currency.get(code, "")
        line = {"code": code, "label": label, "basis": BASIS_TEXT[basis], "currency": cur,
                "rates": sorted(rates.get(code, set()), key=lambda r: Decimal(r.rstrip("%"))), "expected_pax": exp_pax.get(code, 0),
                "logged_pax": logged.get(code, 0), "expected_amount": _money(exp_amt.get(code, Decimal(0))),
                "invoiced_pax": inv_pax.get(code, 0) if code in covered else None,
                "invoiced_amount": _money(inv_amt.get(code, Decimal(0))) if code in covered else None}
        if code in covered:
            line["pax_variance"] = line["invoiced_pax"] - line["expected_pax"]
            line["amount_variance"] = _money(inv_amt.get(code, Decimal(0)) - exp_amt.get(code, Decimal(0)))
            totals[cur]["invoiced"] += inv_amt.get(code, Decimal(0))
            totals[cur]["expected_billed"] += exp_amt.get(code, Decimal(0))
        totals[cur]["expected"] += exp_amt.get(code, Decimal(0))
        lines.append(line)
    for row in unmatched:
        totals[row["currency"]]["invoiced"] += Decimal(row["amount"])

    flight_rows = []
    if inv_flights:
        keys = {(d, k) for d, k, _ in inv_flights} | set(per_flight)
        for d, k in sorted(keys):
            pf = per_flight.get((d, k))
            for code, _, _ in TAX_LINES:
                if code not in covered or code in VAT_OF:
                    continue
                exp = pf["counts"][code] if pf else 0
                got = inv_flights.get((d, k, code), 0)
                if exp or got:
                    flight_rows.append({"date": d, "flight": pf["flight"] if pf else k, "code": code, "expected_pax": exp,
                                        "invoiced_pax": got, "variance": got - exp,
                                        "flight_log_id": pf["flight_log_id"] if pf else None, "in_system": pf is not None})
    return {
        "lines": lines, "flights": flight_rows, "unmatched": unmatched, "by_flight": by_flight,
        # The variance is over the taxes the imported documents bill; the others wait for their documents.
        "totals": {cur: {"expected": _money(t["expected"]), "invoiced": _money(t["invoiced"]) if inv else None,
                         "variance": _money(t["invoiced"] - t["expected_billed"]) if inv else None} for cur, t in sorted(totals.items()) if cur},
        "to_check": to_check, "covered": sorted(covered),
        "invoices": [{"kind": d.kind, "file_name": d.file_name, "invoice_no": d.invoice_no, "uploaded_at": d.uploaded_at.isoformat(),
                      "rows": len(d.rows), "warnings": d.warnings, "details": d.details, "to_check": sum(1 for r in d.rows if r.get("check"))}
                     for d in docs],
        "sources": {"departures": len(check["flights"]), "pob_from_report": sources["pob"], "transit_from_report": sources["transit"]},
        "invoice": None if inv is None else {"file_name": inv.file_name, "invoice_no": inv.invoice_no,
                                             "uploaded_at": inv.uploaded_at.isoformat(), "rows": len(inv.rows), "warnings": inv.warnings},
    }


def invoice_issues(month: date, rec: dict) -> list[dict]:
    """Discrepancies between the invoice and the expected figures, in the shape of the transit check's."""
    if rec["invoice"] is None:
        return []
    m = month.isoformat()
    out = []
    for ln in rec["lines"]:
        if ln["invoiced_pax"] is None:
            continue
        if ln["pax_variance"] or Decimal(ln["amount_variance"]):
            out.append({"key": f"{m}||inv-{ln['code']}", "kind": f"inv-{ln['code']}", "level": "error", "date": m, "flight": "",
                        "message": f"Invoice, {ln['label']}: billed {ln['invoiced_pax']} passengers / {ln['currency']} {ln['invoiced_amount']}; "
                                   f"expected {ln['expected_pax']} / {ln['currency']} {ln['expected_amount']} "
                                   f"(variance {ln['pax_variance']:+d} passengers, {ln['currency']} {ln['amount_variance']})",
                        "flight_log_id": None, "expected": ln["expected_pax"], "entered": ln["invoiced_pax"],
                        "variance": ln["pax_variance"], "amount_variance": ln["amount_variance"], "currency": ln["currency"],
                        "source": "invoice"})
    for fr in rec["flights"]:
        if fr["variance"]:
            out.append({"key": f"{fr['date']}|{transit_check._flight_key(fr['flight'])}|invf-{fr['code']}", "kind": f"invf-{fr['code']}",
                        "level": "error", "date": fr["date"], "flight": fr["flight"],
                        "message": f"Invoice, {LABELS[fr['code']]}: billed {fr['invoiced_pax']}, expected {fr['expected_pax']}"
                                   + ("" if fr["in_system"] else " (no DAC-KTM departure entered for this flight)"),
                        "flight_log_id": fr["flight_log_id"], "expected": fr["expected_pax"], "entered": fr["invoiced_pax"],
                        "variance": fr["variance"], "source": "invoice"})
    for row in rec.get("to_check", []):
        out.append({"key": f"{row.get('date', m)}|{transit_check._flight_key(row.get('flight', ''))}|read-{row['code']}", "kind": "inv-read",
                    "level": "check", "date": row.get("date", m), "flight": row.get("flight", ""),
                    "message": f"Invoice {row['text']}: the scan {row['check']} (read {row['pax']} passengers). Correct it with Check lines",
                    "flight_log_id": None, "expected": None, "entered": row["pax"], "variance": None, "source": "invoice"})
    for row in rec["unmatched"]:
        out.append({"key": f"{m}||inv-unmatched-{row['text'][:40]}", "kind": "inv-unmatched", "level": "error", "date": m, "flight": "",
                    "message": f"Invoice line '{row['text']}' ({row['pax']} passengers, {row['currency']} {row['amount']}) is not a CAAB tax the system knows",
                    "flight_log_id": None, "expected": None, "entered": row["pax"], "variance": None, "source": "invoice"})
    return out


# ------------------------------------------------------------------------------------------------- the whole check

def full_check(db: Session, station: Station, month: date) -> dict:
    """The transit check, the invoice reconciliation, and each discrepancy's resolution status."""
    result = transit_check.check(db, station, month)
    rec = reconcile(db, station, month, result)
    issues = result["issues"] + invoice_issues(month, rec)
    reviews = {r.key: r for r in db.execute(select(DiscrepancyReview).where(
        DiscrepancyReview.station_id == station.id, DiscrepancyReview.month == month)).scalars()}
    names = {u.id: u.full_name for u in db.execute(select(User).where(User.id.in_({r.updated_by for r in reviews.values()}))).scalars()} \
        if reviews else {}
    for x in issues:
        x.setdefault("source", "reports")
        r = reviews.get(x["key"])
        x["status"] = r.status if r else "OPEN"
        x["note"] = r.note if r else ""
        x["updated_by"] = names.get(r.updated_by) if r else None
        x["updated_at"] = r.updated_at.isoformat() if r else None
    issues.sort(key=lambda x: (x["date"], x["flight"], x["level"] != "error"))
    open_ = [x for x in issues if x["status"] not in CLOSED]
    from . import caab_views
    result["documents"] = caab_views.views(db, station, month, result)
    result.update(issues=issues, reconciliation=rec,
                  errors=sum(1 for x in issues if x["level"] == "error"),
                  checks=sum(1 for x in issues if x["level"] == "check"),
                  open_errors=sum(1 for x in open_ if x["level"] == "error"),
                  open_checks=sum(1 for x in open_ if x["level"] == "check"),
                  by_status={s: sum(1 for x in issues if x["status"] == s) for s in STATUSES})
    return result


def months_with_data(db: Session, station: Station) -> list[date]:
    a = set(db.execute(select(TransitImport.month).where(TransitImport.station_id == station.id)).scalars())
    b = set(db.execute(select(TaxInvoice.month).where(TaxInvoice.station_id == station.id)).scalars())
    return sorted(a | b, reverse=True)


def history(db: Session, station: Station, month: date, key: str | None = None) -> list[dict]:
    """The audit trail of a month's check: reports and invoice imported, statuses changed (or one discrepancy's)."""
    q = select(AuditLog).where(
        or_(AuditLog.station_id == station.id, AuditLog.entity_id == str(station.id)),
        AuditLog.action.in_(("transit.imported", "transit.cleared", "tax_invoice.imported", "tax_invoice.removed", "tax_invoice.corrected", "discrepancy.status",
                              "caab_rec.changed", "caab_rec.verified")),
        AuditLog.detail["month"].astext == month.isoformat()).order_by(AuditLog.at.desc())
    if key:
        q = q.where(AuditLog.detail["key"].astext == key)
    return [{"at": a.at.isoformat(), "by": a.actor_email, "action": a.action, "detail": a.detail} for a in db.execute(q.limit(500)).scalars()]


# ------------------------------------------------------------------------------------------------- the report file

def report_xlsx(station: Station, month: date, result: dict) -> bytes:
    rec = result["reconciliation"]
    wb = Workbook()
    ws = wb.active
    ws.title = "Reconciliation"
    bold, head_fill = Font(bold=True), PatternFill("solid", fgColor="1F3A5F")
    ws.append([f"{station.code} CAAB tax reconciliation, {month:%B %Y}"])
    ws["A1"].font = Font(bold=True, size=13)
    inv = rec["invoice"]
    if not rec.get("invoices"):
        ws.append(["No CAAB invoice imported for this month"])
    for d in rec.get("invoices", []):
        ws.append([f"{d['kind']}: {d['invoice_no'] or '(no number)'} - {d['file_name']}" + (f" ({d['to_check']} lines to check)" if d["to_check"] else "")])
    s = rec["sources"]
    ws.append([f"{s['departures']} DAC-KTM departures; POB from H9's POB report on {s['pob_from_report']}, "
               f"transit from H9's transit report on {s['transit_from_report']} (else as entered by the station)"])
    ws.append([])
    heads = ["Tax", "Code", "Who pays", "Currency", "Rate", "Expected passengers", "Logged by station", "Invoiced passengers",
             "Passenger variance", "Expected tax", "Invoiced tax", "Financial variance"]
    ws.append(heads)
    for c in ws[ws.max_row]:
        c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), head_fill, Alignment(wrap_text=True, vertical="top")
    num = lambda v: None if v is None else float(v)
    for ln in rec["lines"]:
        ws.append([ln["label"], ln["code"], ln["basis"], ln["currency"], " / ".join(ln["rates"]), ln["expected_pax"], ln["logged_pax"],
                   ln["invoiced_pax"], ln.get("pax_variance"), num(ln["expected_amount"]), num(ln["invoiced_amount"]),
                   num(ln.get("amount_variance"))])
    for row in rec["unmatched"]:
        ws.append([f"Not matched: {row['text']}", "", "", row["currency"], row["rate"] or "", None, None, row["pax"], None, None,
                   float(row["amount"]), float(row["amount"])])
    ws.append([])
    for cur, t in rec["totals"].items():
        ws.append([f"Total {cur}", "", "", cur, "", None, None, None, None, num(t["expected"]), num(t["invoiced"]), num(t["variance"])])
        for c in ws[ws.max_row]:
            c.font = bold
    for col in "JKL":
        for c in ws[col][5:]:
            c.number_format = "#,##0.00"
    for i, w in enumerate([44, 16, 36, 9, 12, 11, 11, 11, 11, 15, 15, 15], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    if rec["flights"]:
        wf = wb.create_sheet("By flight")
        wf.append(["Date", "Flight", "Tax", "Expected passengers", "Invoiced passengers", "Variance"])
        for c in wf[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), head_fill
        for fr in rec["flights"]:
            wf.append([fr["date"], fr["flight"], LABELS[fr["code"]], fr["expected_pax"], fr["invoiced_pax"], fr["variance"]])
        for i, w in enumerate([12, 10, 44, 12, 12, 10], start=1):
            wf.column_dimensions[get_column_letter(i)].width = w

    wd = wb.create_sheet("Discrepancies")
    wd.append(["Date", "Flight", "Type", "Discrepancy", "Expected", "Entered / billed", "Variance", "Status", "Note", "Updated by", "Updated at"])
    for c in wd[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), head_fill
    for x in result["issues"]:
        wd.append([x["date"], x["flight"], "Error" if x["level"] == "error" else "Check", x["message"], x["expected"], x["entered"],
                   x["variance"], x["status"].title(), x["note"], x["updated_by"] or "", (x["updated_at"] or "")[:16].replace("T", " ")])
    for i, w in enumerate([12, 9, 8, 90, 10, 12, 9, 14, 40, 20, 17], start=1):
        wd.column_dimensions[get_column_letter(i)].width = w
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
