"""An agent's or airport's invoice for a station whose own invoice layout is not set up: read from a table (Excel, or a
PDF whose text has a table) with a row per service line, so it can be reconciled in the station summary like the
invoices that have their own reader.

The table needs a header row with the service (SERVICE / DESCRIPTION / PARTICULARS) and the AMOUNT. DATE, FLIGHT,
FLIGHT OUT, A/C TYPE, QTY and RATE are read when present: with DATE and FLIGHT the invoice is compared flight by
flight as well. Each line's service is matched to the station's agreement (by its name or code, or the closest name);
a line that matches none is kept under its own name, so it shows as a difference.

The system's template (download) has this layout, with the agreement's services to pick from.
"""
from __future__ import annotations

import difflib
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy.orm import Session

from ..models import Station
from .flights import station_services

CENT = Decimal("0.01")


class ReadError(ValueError):
    pass


def services(db: Session, station: Station, kind: str, day: date) -> list[dict]:
    """The agreement's services on this invoice (contracts of this invoice kind), once each."""
    out: dict[str, dict] = {}
    for s in station_services(db, station.id, day):
        if s.get("invoice_kind") == kind and s["code"] not in out:
            out[s["code"]] = {"code": s["code"], "name": s["name"], "unit": s.get("unit") or "", "rate": s.get("rate"),
                              "currency": s.get("currency") or ""}
    return sorted(out.values(), key=lambda x: x["name"].lower())


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def match(text: str, svc: list[dict]) -> tuple[str | None, str]:
    """(agreement service name, how it was matched) for an invoice line's text; (None, "") when none fits."""
    t = _norm(text)
    if not t:
        return None, ""
    for s in svc:
        if t in (_norm(s["name"]), _norm(s["code"])):
            return s["name"], "exact"
    inside = [s for s in svc if len(_norm(s["name"])) >= 4 and (_norm(s["name"]) in t or t in _norm(s["name"]))]
    if len(inside) == 1:
        return inside[0]["name"], "close"
    names = {_norm(s["name"]): s["name"] for s in svc}
    best = difflib.get_close_matches(t, list(names), n=1, cutoff=0.8)
    if best:
        return names[best[0]], "close"
    return None, ""


def _dec(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v))
    s = re.sub(r"[^\d.\-]", "", str(v).replace(",", ""))
    try:
        return Decimal(s) if s not in ("", "-", ".", "-.") else None
    except InvalidOperation:
        return None


def _date(v: Any) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v or "").strip()
    for f in ("%d-%b-%Y", "%d-%b-%y", "%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d.%m.%Y", "%d %b %Y", "%d-%m-%Y", "%d %B %Y"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def _flight(v: Any) -> str:
    s = re.sub(r"[\s\-]", "", str(v or "")).upper()
    m = re.fullmatch(r"([A-Z0-9]{2})0*(\d{1,4})[A-Z]?", s)
    return f"{m.group(1)}{m.group(2)}" if m else s


def _col(head: dict[int, str], *words: str, exclude: tuple[int, ...] = ()) -> int | None:
    for w in words:
        for c, v in head.items():
            if c not in exclude and w in v:
                return c
    return None


def read(data: bytes, svc: list[dict], date_from: date, date_to: date) -> dict:
    """The invoice read: {invoice_no, period_from, period_to, flights, summary, grand_total, warnings}."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception:
        raise ReadError("The file could not be read. Save it as .xlsx (or a PDF with a text table) and try again.") from None
    for ws in wb.worksheets:
        if ws.title == "Services":
            continue
        grid = [list(r) for r in ws.iter_rows(values_only=True)]
        invoice_no, p_from, p_to = "", None, None
        for r in grid[:15]:
            for i, v in enumerate(r):
                if not isinstance(v, str):
                    continue
                u = v.strip().upper()
                nxt = next((x for x in r[i + 1:] if x not in (None, "")), None)
                if re.match(r"(INVOICE|BILL)\s*(NO|NUMBER|#)", u):
                    m = re.match(r"\s*(?:INVOICE|BILL)\s*(?:NO|NUMBER|#)\.?\s*[:\-#]?\s*(.*)$", v, re.I)
                    invoice_no = ((m.group(1).strip() if m else "") or str(nxt or "").strip())[:60]
                elif re.match(r"PERIOD\s*FROM", u):
                    p_from = _date(nxt)
                elif re.match(r"PERIOD\s*TO", u):
                    p_to = _date(nxt)
        for hi, r in enumerate(grid):
            head = {i: re.sub(r"\s+", " ", str(v)).strip().upper() for i, v in enumerate(r) if isinstance(v, str) and v.strip()}
            desc = _col(head, "SERVICE", "DESCRIPTION", "PARTICULAR", "ITEM")
            amt = _col(head, "AMOUNT", "TOTAL", exclude=(desc,) if desc is not None else ())
            if desc is None or amt is None or amt == desc:
                continue
            c_date = _col(head, "DATE")
            c_out = _col(head, "FLIGHT OUT", "OUTBOUND", "DEPARTURE FLIGHT", "FLT OUT")
            c_flt = _col(head, "FLIGHT", "FLT", exclude=(c_out,) if c_out is not None else ())
            c_type = _col(head, "A/C TYPE", "AIRCRAFT TYPE", "AC TYPE", "TYPE")
            c_qty = _col(head, "QTY", "QUANTITY", "UNITS", "NOS", "PAX", exclude=(desc, amt))
            c_rate = _col(head, "RATE", "UNIT PRICE", "PRICE")
            blocks: dict[tuple[str, str, str], dict] = {}
            warnings: list[str] = []
            lines = 0
            for n, row in enumerate(grid[hi + 1:], start=hi + 2):
                cells = row + [None] * 30
                text = str(cells[desc] or "").strip()
                if not text:
                    continue
                if re.match(r"(GRAND\s+|SUB\s*|NET\s+)?TOTAL\b|VAT\b", text, re.I) and (c_date is None or not cells[c_date]):
                    if re.match(r"VAT\b", text, re.I):
                        warnings.append(f"Row {n}: '{text[:40]}' is VAT: not compared (the agreement rates are without VAT)")
                    continue
                amount = _dec(cells[amt])
                if amount is None:
                    continue
                qty = _dec(cells[c_qty]) if c_qty is not None else None
                rate = _dec(cells[c_rate]) if c_rate is not None else None
                if qty is None:
                    qty = (amount / rate).quantize(Decimal("0.001")) if rate else Decimal(1)
                if rate is None:
                    rate = (amount / qty).quantize(CENT) if qty else amount
                if (rate * qty - amount).copy_abs() > Decimal("0.05"):
                    warnings.append(f"Row {n}: {qty.normalize():f} x {rate.normalize():f} = {rate * qty:,.2f}, but the amount is {amount:,.2f}")
                day = _date(cells[c_date]) if c_date is not None else None
                if c_date is not None and day is None:
                    warnings.append(f"Row {n}: '{cells[c_date]}' is not a date: the line is left out")
                    continue
                name, how = match(text, svc)
                remark = ""
                if name is None:
                    name = text[:80]
                    warnings.append(f"Row {n}: '{text[:60]}' is not a service in the agreement: shown under its own name")
                elif how == "close":
                    remark = f"invoice says '{text[:60]}'"
                fin = _flight(cells[c_flt]) if c_flt is not None else ""
                fout = _flight(cells[c_out]) if c_out is not None else ""
                actype = str(cells[c_type] or "").strip().upper()[:10] if c_type is not None else ""
                d_iso = (day or p_from or date_from).isoformat()
                key = (d_iso, fin, fout) if day else ("period", "", "")
                b = blocks.setdefault(key, {"sta": d_iso, "std": d_iso, "flight_in": fin if day else "", "flight_out": fout if day else "",
                                            "type": actype, "items": [], "whole_period": day is None})
                b["type"] = b["type"] or actype
                b["items"].append({"description": name, "qty": f"{qty.normalize():f}", "rate": f"{rate.quantize(CENT):f}",
                                   "amount": f"{amount.quantize(CENT):f}", "remark": remark})
                lines += 1
            if not lines:
                continue
            days = sorted(k[0] for k in blocks if k[0] != "period")
            period_from = p_from or (date.fromisoformat(days[0]) if days else date_from)
            period_to = p_to or (date.fromisoformat(days[-1]) if days else date_to)
            if any(k[0] == "period" for k in blocks):
                warnings.append("Lines with no date are compared for the whole period only, not flight by flight")
                pb = blocks[("period", "", "")]
                pb["sta"] = pb["std"] = period_from.isoformat()
                pb["flight_in"] = "ALL"
            if c_flt is None and days:
                warnings.append("The invoice has no flight column: its lines are compared by date")
            total = sum((Decimal(i["amount"]) for b in blocks.values() for i in b["items"]), Decimal(0))
            return {"invoice_no": invoice_no, "period_from": period_from.isoformat(), "period_to": period_to.isoformat(),
                    "flights": list(blocks.values()), "summary": [], "grand_total": {"total": f"{total.quantize(CENT):f}"},
                    "standard": True, "warnings": warnings[:50]}
    raise ReadError("No invoice lines were found. The invoice needs a header row with the service (SERVICE or DESCRIPTION) and "
                    "the AMOUNT; DATE, FLIGHT, A/C TYPE, QTY and RATE are read when present. Download the template to see the layout.")


def template(station: Station, kind_label: str, svc: list[dict], date_from: date, date_to: date) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Invoice"
    ws.append([f"{station.code} {kind_label.lower()}: enter the invoice's lines as billed"])
    ws.append(["Invoice No:", ""])
    ws.append(["Period from:", date_from])
    ws.append(["Period to:", date_to])
    ws.append([])
    ws.append(["Date", "Flight", "Flight out", "A/C type", "Service", "Qty", "Rate", "Amount", "Remark"])
    ws["A1"].font = Font(bold=True, size=13)
    for c in ("B3", "B4"):
        ws[c].number_format = "dd-mmm-yyyy"
    for c in ws[6]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A5F")
    for r in range(7, 507):
        ws.cell(row=r, column=1).number_format = "dd-mmm-yyyy"
        ws.cell(row=r, column=8).value = f'=IF(OR(F{r}="",G{r}=""),"",F{r}*G{r})'
    for i, w in enumerate([13, 10, 10, 10, 44, 9, 11, 13, 30], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    sv = wb.create_sheet("Services")
    sv.append(["Service (as in the agreement)", "Code", "Unit", "Rate", "Currency"])
    for c in sv[1]:
        c.font = Font(bold=True)
    for s in svc:
        sv.append([s["name"], s["code"], s["unit"], float(s["rate"]) if s.get("rate") not in (None, "") else None, s["currency"]])
    for i, w in enumerate([50, 22, 18, 10, 9], start=1):
        sv.column_dimensions[get_column_letter(i)].width = w
    if svc:
        dv = DataValidation(type="list", formula1=f"=Services!$A$2:$A${len(svc) + 1}", allow_blank=True, showErrorMessage=False)
        ws.add_data_validation(dv)
        dv.add("E7:E506")
    ws.append([])
    ws["A508"] = ("One row per service line of the invoice. Date and Flight: the flight it was billed for (leave them blank for a "
                  "line for the whole period). Amount: as billed; Qty x Rate is filled in if left. Pick the service from the list.")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
