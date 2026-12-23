"""Readers for three more invoices, each kept in its own layout for the paper view:

- Dammam, Dammam Airports (DACO): one PDF with a tax invoice per charge (GPU, bridge, CUTE, passenger international,
  check-in counters, landing and security, VDGS, baggage), each followed by its "Invoice Details" report.
- Dammam, Saudi Ground Services (SGS): one PDF with a tax invoice per bill (EBT commission, basic handling, extra
  services), each with its page of lines.
- Kathmandu, Nepal Airlines Corporation (NAC): the scanned cover letter and tax invoices (a text layer read by OCR,
  so the reader is tolerant of its misreadings and checks its sums against the printed totals).

Every reader returns the station summary's shape: one whole-period block per invoice holding its lines (named as the
station summary's lines, so they meet the flight log's), plus "invoices" with what the paper view shows. Bank details
printed on the invoices are not kept.
"""
import io
import re
from datetime import date, datetime
from decimal import Decimal

import pdfplumber

CENT = Decimal("0.01")


class ReadError(ValueError):
    pass


def _d(s: str | None) -> Decimal:
    s = (s or "").replace(",", "").replace(" ", "").strip()
    if not s or s in ("-", "--"):
        return Decimal(0)
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    v = Decimal(s)
    return -v if neg else v


def _m(v: Decimal) -> str:
    return f"{v.quantize(CENT):f}"


def _q(v: Decimal) -> str:
    return f"{v.normalize():f}" if v == v.to_integral_value() else f"{v:f}"


def _pages(data: bytes) -> list[pdfplumber.page.Page]:
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception as e:  # noqa: BLE001 - any unreadable file
        raise ReadError("This file could not be opened as a PDF.") from e
    return pdf


def _block(no: str, p_from: date, items: list[dict], p_to: date | None = None) -> dict:
    """A whole-period block: the invoice's lines, not split by flight."""
    d = p_from.isoformat()
    return {"sta": d, "std": d, "period_to": p_to.isoformat() if p_to else None, "flight_in": no, "flight_out": "", "type": "", "items": items, "whole_period": True,
            "total": _m(sum((_d(i["amount"]) for i in items), Decimal(0)))}


def _item(line: str, qty: Decimal, amount: Decimal) -> dict:
    rate = amount / qty if qty else amount
    return {"description": line, "qty": _q(qty), "rate": _m(rate), "amount": _m(amount)}


# --------------------------------------------------------------------------------------------- Dammam Airports (DACO)

DACO_LINES = [
    ("Ground power unit", ["DACO_GPU_C", "DACO_GPU_E", "DACO_GPU_F"], False),
    ("Passenger loading bridge", ["DACO_PBB_C", "DACO_PBB_E", "DACO_PBB_EPLUS", "DACO_PBB_F"], False),
    ("CUTE charge", ["DACO_CUTE"], False),
    ("ABC departing pax, international", ["DACO_ABC_INTL_DEP"], False),
    ("ABC transfer departing pax", ["DACO_ABC_INTL_TRF"], False),
    ("Check-in counters, shared spaces", ["DACO_CHECKIN_SHARED"], False),
    ("Security service, departing pax", ["DACO_SECURITY_DEP"], False),
    ("Landing", ["DACO_LANDING_A319", "DACO_LANDING_A320"], False),
    ("Excess parking", ["DACO_EXCESS_PARKING"], False),
    ("VDGS", ["DACO_VDGS"], False),
    ("Baggage and handling charge", ["DACO_BAGGAGE_SYSTEM"], False),
]
DACO_NOTES = {
    "Check-in counters, shared spaces": "DACO bills each counter for each flight (30.6 per counter, usually 3 counters): "
                                        "the quantity here is the flights, the amount is what matters.",
    "Baggage and handling charge": "DACO counts the arriving and departing passengers' bags together at 1.6 each.",
}
# Printed charge name -> the summary line
DACO_CHARGE = {
    "GROUND POWER UNIT CHARGE": "Ground power unit", "PLB": "Passenger loading bridge", "CUTE CHARGES": "CUTE charge",
    "ARRIVAL-ABC PAX INT": "ABC arriving pax, international", "TRANSFER DEP": "ABC transfer departing pax",
    "DEP-ABC PAX INT": "ABC departing pax, international", "CHECK IN COUNTERS-SHARED SPACES": "Check-in counters, shared spaces",
    "SECURITY SERVICE- DEP": "Security service, departing pax", "LANDING": "Landing", "EXCESS PARKING": "Excess parking",
    "VDGS": "VDGS", "BAGGAGE AND HANDLING CHARGE": "Baggage and handling charge",
}
# Each invoice's detail report: its columns as printed (the numbers on a row, in order, up to the terminal).
DACO_COLUMNS = {
    "Ground Power Unit": ["Flight Total", "GPU Usage Time (S)", "GPU Amount", "Arr. PAX", "Dep. PAX", "MTOW"],
    "Passenger Loading Bridge": ["Flight Total", "Psngr Ld Bridge", "Arr. PAX", "Dep. PAX", "MTOW"],
    "CUTE Charge": ["Flight Total", "Landing", "Dep. PAX", "MTOW"],
    "Passenger International": ["Flight Total", "Trans Dep. Amt", "ARR-ABC PAX INT", "DEP-ABC PAX INT", "Transfer DEP",
                                "Arr. PAX", "Dep. PAX", "MTOW"],
    "Landing Charge": ["Flight Total", "Debit", "Discount", "Trans Dep. Amt", "Excess Parking", "Guard. Service", "Landing",
                       "ARR Sec. Service", "DEP Security Ser Amt", "Transportation", "Arr. PAX", "Dep. PAX", "MTOW"],
    "VDGS": ["Flight Total", "VDGS", "Arr. PAX", "Dep. PAX", "MTOW"],
    "Baggage Revenue": ["Flight Total", "Baggage Amount", "Baggage Count"],
}
_GRG = re.compile(r"(\d{2})-(\d{2})-(20\d{2})")
_REG = re.compile(r"9N[A-Z]{3}(?=\s|$)")


def _daco_detail(kind: str, lines: list[str]) -> list[dict]:
    """The rows of one invoice's detail report: each row's numbers line carries the registration; the lines with the
    flight's times are its arrival (before) and departure (after)."""
    rows: list[dict] = []
    if kind == "Check In Counters":
        for ln in lines:
            m = re.match(r"([\d.]+) (\d+) H9 [ID] (\d+) (\w{3} \d+, \d{4}) (\d\d:\d\d):\d\d (\w+) (\w{3} \d+, \d{4}) (\d\d:\d\d):\d\d "
                         r"(\w{3} \d+, \d{4}) (\d\d:\d\d)", ln)
            if m:
                atad = datetime.strptime(m.group(4), "%b %d, %Y").date()
                opened = datetime.strptime(m.group(7), "%b %d, %Y").date()
                rows.append({"date": opened.isoformat(), "flights": [f"H9{m.group(2)}"], "reg": "",
                             "cells": [m.group(1), m.group(2), m.group(3), f"{atad:%d %b} {m.group(5)}", m.group(6),
                                       f"{opened:%d %b} {m.group(8)}", f"{m.group(10)}"], "total": m.group(1)})
        return rows
    cols = DACO_COLUMNS.get(kind)
    if cols is None:
        return rows
    data_idx = [i for i, ln in enumerate(lines) if _REG.search(ln)]
    time_line = re.compile(r"^\d{4,6}\s.*\b5\d\d\s*$")
    ends_flight = re.compile(r"\b5\d\d\s*$")
    owner: dict[int, int] = {}          # time line -> the data line it belongs to
    for n, i in enumerate(data_idx):
        if ends_flight.search(lines[i]):
            continue                   # a row with one flight carries it on its own line
        prev = data_idx[n - 1] if n else -1
        between = [j for j in range(prev + 1, i) if time_line.match(lines[j])]
        free = [j for j in between if j not in owner]
        if free:
            owner[free[-1]] = i
        nxt = data_idx[n + 1] if n + 1 < len(data_idx) else len(lines)
        after = [j for j in range(i + 1, nxt) if time_line.match(lines[j])]
        if after:
            nxt_needs_head = nxt < len(lines) and not ends_flight.search(lines[nxt])
            if len(after) >= 2 or not nxt_needs_head:
                owner[after[0]] = i
    for n, i in enumerate(data_idx):
        ln = lines[i]
        parts = [lines[j] for j in sorted(j for j, o in owner.items() if o == i and j < i)] + [ln] + \
                [lines[j] for j in sorted(j for j, o in owner.items() if o == i and j > i)]
        flights = []
        for part in parts:
            f = ends_flight.search(part)
            if f and f"H9{f.group(0).strip()}" not in flights:
                flights.append(f"H9{f.group(0).strip()}")
        dates = [f"{y}-{mo}-{d}" for part in parts for d, mo, y in _GRG.findall(part)]
        before_term = ln.split(" T1 ")[0] if " T1 " in ln else ln.split(" T")[0]
        nums = [t for t in before_term.split() if re.fullmatch(r"[\d,]+(?:\.\d+)?", t) and not re.fullmatch(r"\d\d\.\d\d\.\d{4}", t)]
        if kind == "Baggage Revenue":
            cells = nums[:3]
        else:
            cells = nums[:len(cols)]
        rows.append({"date": dates[-1] if dates else "", "flights": flights, "reg": _REG.search(ln).group(0),
                     "cells": cells, "total": nums[0] if nums else "0"})
    return rows


def read_daco(data: bytes) -> dict:
    pdf = _pages(data)
    texts = [(p.extract_text() or "") for p in pdf.pages]
    if not any("Dammam Airports" in t for t in texts):
        raise ReadError("This is not a Dammam Airports (DACO) invoice.")
    warnings: list[str] = []
    invoices: list[dict] = []
    cur: dict | None = None
    for t in texts:
        lines = t.splitlines()
        head = re.search(r"Invoice Number:\s*([\d-]+)\s*:.*?([A-Za-z][A-Za-z ]+?) Invoice\s*$", lines[0] if lines else "")
        if head and "Tax Invoice" in t:
            dates = re.search(r"Issue Date:.*\n(\d{4}-\d\d-\d\d) (\d{4}) (\d\d) (\d{4}-\d\d-\d\d)", t)
            doc = re.search(r"Invoice Doc\. Number:\s*(\d+)", t)
            charges = []
            for k, ln in enumerate(lines):
                m = re.search(r"(\d[\d,]*) ([\d,]+\.\d\d) ([\d,]+\.\d\d) ([\d,]+\.\d\d)\s*$", ln)
                if m and not ln.startswith("Total") and k + 1 < len(lines):
                    name = lines[k + 1].strip()
                    charges.append({"name": name, "pax": m.group(1), "amount": m.group(2), "vat": m.group(3), "total": m.group(4)})
            tot = re.search(r"Total Invoice Charges ([\d,]+\.\d\d) ([\d,]+\.\d\d) ([\d,]+\.\d\d)", t)
            words = re.search(r"Total\s*:\s*[\d,]+\.\d\d\s+(.+? SAR)", t)
            cur = {"no": head.group(1), "title": head.group(2).strip(), "doc_no": doc.group(1) if doc else "",
                   "due": dates.group(1) if dates else "", "period": f"{dates.group(2)} {dates.group(3)}" if dates else "",
                   "issue": dates.group(4) if dates else "", "charges": charges,
                   "total": tot.group(1) if tot else _m(sum((_d(c["amount"]) for c in charges), Decimal(0))),
                   "vat": tot.group(2) if tot else "0.00", "gross": tot.group(3) if tot else "",
                   "words": words.group(1) if words else "", "columns": [], "rows": [], "detail_total": None,
                   "items_count": None, "from": None, "to": None}
            invoices.append(cur)
            continue
        if cur is None or "Invoice Details" not in t:
            continue
        per = re.search(r"From:\s*(\d\d)\.(\d\d)\.(\d{4})\s*-\s*To:\s*(\d\d)\.(\d\d)\.(\d{4})", t)
        if per:
            cur["from"] = date(int(per.group(3)), int(per.group(2)), int(per.group(1))).isoformat()
            cur["to"] = date(int(per.group(6)), int(per.group(5)), int(per.group(4))).isoformat()
        kind = next((k for k in [*DACO_COLUMNS, "Check In Counters"] if k.lower() in cur["title"].lower()), cur["title"])
        cur["columns"] = (["Flight Total", "Flight NO", "No Of Hours", "ATAD", "Counter", "Actual Open", "Actual Closing"]
                          if kind == "Check In Counters" else DACO_COLUMNS.get(kind, []))
        cur["rows"] += _daco_detail(kind, lines)
        it = re.search(r"Item:\s*(\d+)", t)
        if it:
            cur["items_count"] = int(it.group(1))
        g = re.search(r"Invoice - Total\s*([\d,.]+)", t)
        if g:
            cur["detail_total"] = g.group(1)
    if not invoices:
        raise ReadError("No Dammam Airports tax invoice was found in this PDF.")

    items: dict[str, list[Decimal]] = {}
    for inv in invoices:
        if inv["items_count"] is not None and inv["items_count"] != len(inv["rows"]):
            warnings.append(f"{inv['title']} invoice {inv['no']}: the report has {inv['items_count']} items, {len(inv['rows'])} read")
        row_sum = sum((_d(r["total"]) for r in inv["rows"]), Decimal(0))
        if inv["rows"] and (row_sum - _d(inv["total"])).copy_abs() >= Decimal("0.05"):
            warnings.append(f"{inv['title']} invoice {inv['no']}: the report's rows add up to {_m(row_sum)}, the invoice to {inv['total']}")
        for c in inv["charges"]:
            amount = _d(c["amount"])
            line = DACO_CHARGE.get(c["name"].upper().strip(), c["name"].title())
            c["line"] = line
            if amount == 0:
                continue
            pax = _d(c["pax"])
            if pax:
                qty = pax
            elif line == "Landing":
                i = DACO_COLUMNS["Landing Charge"].index("Landing")
                qty = Decimal(sum(1 for r in inv["rows"] if len(r["cells"]) > i and _d(r["cells"][i]) > 0))
            elif line == "Excess parking":
                i = DACO_COLUMNS["Landing Charge"].index("Excess Parking")
                qty = Decimal(sum(1 for r in inv["rows"] if len(r["cells"]) > i and _d(r["cells"][i]) > 0)) or Decimal(1)
            elif line == "Baggage and handling charge":
                qty = sum((_d(r["cells"][2]) for r in inv["rows"] if len(r["cells"]) > 2), Decimal(0))
            elif line == "Check-in counters, shared spaces":
                qty = Decimal(len({(r["date"], tuple(r["flights"])) for r in inv["rows"]}))
            else:
                qty = Decimal(len(inv["rows"])) or Decimal(1)
            c["qty"] = _q(qty)
            q, a = items.setdefault(line, [Decimal(0), Decimal(0)])
            items[line] = [q + qty, a + amount]

    froms = [i["from"] for i in invoices if i["from"]]
    tos = [i["to"] for i in invoices if i["to"]]
    if not froms:
        raise ReadError("The invoice period (From - To) was not found on the Invoice Details pages.")
    p_from, p_to = date.fromisoformat(min(froms)), date.fromisoformat(max(tos))
    total = sum((_d(i["total"]) for i in invoices), Decimal(0))
    period = invoices[0]["period"].replace(" ", "-")
    block = _block(f"DACO {period}", p_from, [_item(k, q, a) for k, (q, a) in items.items()], p_to)
    return {"invoice_no": f"DACO {period} ({len(invoices)} invoices)", "invoice_date": max(i["issue"] for i in invoices),
            "period_from": p_from.isoformat(), "period_to": p_to.isoformat(), "summary": [], "flights": [block],
            "grand_total": {"amount": _m(total), "vat": "0.00", "total": _m(total)},
            "invoices": invoices, "warnings": warnings}


# ------------------------------------------------------------------------------------- Saudi Ground Services (SGS)

SGS_LINES = [
    ("Basic ground handling", ["SGS_TURN", "SGS_TURN_NIGHT", "SGS_TURN_3209"], False),
    ("Excess baggage ticket (incl. VAT)", ["SGS_EBT"], False),
    ("ACU", ["SGS_ACU"], False),
    ("GPU", ["SGS_GPU"], False),
    ("ASU", ["SGS_ASU"], False),
    ("Baggage cart for left behind baggage", ["SGS_LB_CART"], False),
    ("Crew bus", ["SGS_CREW_BUS"], False),
    ("General cargo - apron transportation", ["SGS_CARGO_APRON"], False),
    ("Lavatory service", ["SGS_TOILET"], False),
    ("Water service", ["SGS_WATER"], False),
    ("Pax bus", ["SGS_PAX_BUS", "SGS_PAX_BUS_ADDL"], False),
    ("Push back", ["SGS_PUSHBACK"], False),
    ("Stationery extra baggage tag", ["SGS_DCS_EXTRA"], False),
    ("DCS stationery", ["SGS_DCS_STATIONERY"], False),
    ("Windshield cleaning", ["SGS_WINDSHIELD"], False),
    ("Wheelchair", ["SGS_WHEELCHAIR"], False),
    ("Medical lift", ["SGS_MEDICAL_LIFT"], False),
    ("Towing", ["SGS_TOWING"], False),
    ("Headset", ["SGS_HEADSET"], False),
    ("Pax step", ["SGS_PAX_STEP"], False),
    ("Crew handling", ["SGS_CREW_HANDLING"], False),
    ("Offload no-show baggage", ["SGS_OFFLOAD_NOSHOW"], False),
    ("GACA charges", ["SGS_GACA_ARR", "SGS_GACA_DEP"], False),
    ("Departure delay", ["SGS_DELAY_20", "SGS_DELAY_40"], False),
]
SGS_NOTES = {"Excess baggage ticket (incl. VAT)": "SGS bills SAR 20 a ticket plus 15% VAT (23 in the agreement)."}
SGS_NAME = [
    (r"BASIC GROUND HANDLING", "Basic ground handling"), (r"EXCESS BAGGAGE TICKET", "Excess baggage ticket (incl. VAT)"),
    (r"^ACU\b", "ACU"), (r"^GPU|GROUND POWER", "GPU"), (r"^ASU|AIR START", "ASU"),
    (r"BAGGAGE CART", "Baggage cart for left behind baggage"), (r"CREW BUS", "Crew bus"),
    (r"CARGO.*APRON", "General cargo - apron transportation"), (r"LAVATORY|TOILET", "Lavatory service"),
    (r"WATER", "Water service"), (r"PAX BUS|PASSENGER BUS", "Pax bus"), (r"PUSH ?BACK", "Push back"),
    (r"EXTRA BAGGAGE TAG|EXTRA BOARDING", "Stationery extra baggage tag"), (r"STATION(?:A|E)RY", "DCS stationery"),
    (r"WINDSHIELD", "Windshield cleaning"), (r"WHEEL ?CHAIR", "Wheelchair"), (r"MEDICAL LIFT|AMBULIFT", "Medical lift"),
    (r"TOWING", "Towing"), (r"HEAD ?SET", "Headset"), (r"PAX STEP|PASSENGER STEP", "Pax step"), (r"CREW HANDLING", "Crew handling"),
    (r"NO.?SHOW", "Offload no-show baggage"), (r"GACA", "GACA charges"), (r"DELAY", "Departure delay"),
]


def _sgs_line(name: str) -> str:
    up = name.upper()
    for pat, line in SGS_NAME:
        if re.search(pat, up):
            return line
    return name.title()


def read_sgs(data: bytes) -> dict:
    pdf = _pages(data)
    texts = [(p.extract_text() or "") for p in pdf.pages]
    if not any("Saudi Ground Services" in t for t in texts):
        raise ReadError("This is not a Saudi Ground Services (SGS) invoice.")
    warnings: list[str] = []
    invoices: dict[str, dict] = {}
    order: list[str] = []
    for p, t in zip(pdf.pages, texts):
        no = re.search(r"INVOICE NO\s+(\d+)", t)
        if not no:
            continue
        inv = invoices.get(no.group(1))
        if inv is None:
            inv = invoices[no.group(1)] = {"no": no.group(1), "location": "", "customer_ref": "", "date": "", "supply": "",
                                           "title": "", "period": "", "amount": "", "vat_rate": "", "vat": "", "total": "",
                                           "words": "", "lines": []}
            order.append(no.group(1))
        if "Total Amount Due" in t:
            loc = re.search(r"Location\s+([A-Z]{3})", t)
            ref = re.search(r"\n((?:.*\n)?)(.*?)(\d{4}-\d\d-\d\d) .*?([0-9]+) Days.*?(\d{4}-\d\d-\d\d)", t)
            per = re.search(r"(\d{4}-\d\d-\d\d) - (\d{4}-\d\d-\d\d) \d{4}-\d\d-\d\d - \d{4}-\d\d-\d\d([\d,]+\.\d\d)", t)
            title = re.search(r"\n(EBT & TICKET SALES COMMISSION|The Charges for Ground Handling Service for)", t)
            vat = re.search(r"\n(\d+)% \S+ ([\d,]+\.\d\d)", t)
            tot = re.search(r"Total Amount Due Including VAT.*\n([\d,]+\.\d\d)", t)
            words = re.search(r"Amount in Words.*\n([A-Z][A-Z\- &\n]*?ONLY)", t)
            cref = ""
            for part in ((ref.group(1) or ""), ref.group(2)) if ref else ():
                toks = [x for x in part.split() if x.isascii()]
                if toks and len(toks) % 2 == 0 and toks[:len(toks) // 2] == toks[len(toks) // 2:]:
                    cref = (cref + " " + " ".join(toks[:len(toks) // 2])).strip()
            inv.update({"location": loc.group(1) if loc else "", "customer_ref": cref,
                        "date": ref.group(3) if ref else "", "terms": f"{ref.group(4)} Days" if ref else "",
                        "supply": ref.group(5) if ref else "",
                        "title": (title.group(1) + (" Period" if title.group(1).endswith("for") else "")) if title else "",
                        "period": f"{per.group(1)} - {per.group(2)}" if per else "", "amount": per.group(3) if per else "",
                        "vat_rate": f"{vat.group(1)}%" if vat else "", "vat": vat.group(2) if vat else "",
                        "total": tot.group(1) if tot else "", "words": " ".join(words.group(1).split()) if words else ""})
        for table in p.extract_tables():
            for r in table:
                if not r or not (r[0] or "").strip().isdigit():
                    continue
                cells = [(c or "").replace("\n", " ").strip() for c in r]
                nums = [c for c in cells if re.fullmatch(r"[\d,]+\.\d\d", c)]
                if len(nums) < 5:
                    continue
                qty, rate, taxable, vat_total, incl = nums[-5:]
                vat_rate = next((c for c in cells if re.fullmatch(r"\d+%", c)), "")
                name = cells[1]
                texts_ = [c for c in cells[2:] if c and not re.fullmatch(r"[\d,]+\.\d\d|\d+%", c)]
                inv["lines"].append({"sn": cells[0], "name": name, "aircraft": texts_[0] if texts_ else "",
                                     "flight_type": texts_[1].replace("TURNARO UND", "TURNAROUND") if len(texts_) > 1 else "",
                                     "qty": qty, "rate": rate, "taxable": taxable, "vat_rate": vat_rate, "vat": vat_total,
                                     "incl": incl, "line": _sgs_line(name)})
    if not invoices:
        raise ReadError("No SGS invoice number was found in this PDF.")
    items: dict[str, list[Decimal]] = {}
    p_from = p_to = None
    for no in order:
        inv = invoices[no]
        s = sum((_d(x["incl"]) for x in inv["lines"]), Decimal(0))
        if inv["total"] and (s - _d(inv["total"])).copy_abs() >= CENT:
            warnings.append(f"SGS invoice {no}: its lines add up to {_m(s)}, the invoice to {inv['total']}")
        for x in inv["lines"]:
            q, a = items.get(x["line"], [Decimal(0), Decimal(0)])
            items[x["line"]] = [q + _d(x["qty"]), a + _d(x["incl"])]
        if inv["period"]:
            f, t_ = (date.fromisoformat(v.strip()) for v in inv["period"].split(" - "))
            p_from = min(p_from, f) if p_from else f
            p_to = max(p_to, t_) if p_to else t_
    if p_from is None:
        raise ReadError("The SGS invoice period was not found.")
    invs = [invoices[n] for n in order]
    total = sum((_d(i["total"]) for i in invs), Decimal(0))
    block = _block("SGS " + "/".join(order), p_from, [_item(k, q, a) for k, (q, a) in items.items()], p_to)
    return {"invoice_no": "/".join(order)[:60], "invoice_date": max(i["date"] for i in invs), "period_from": p_from.isoformat(),
            "period_to": p_to.isoformat(), "summary": [], "flights": [block],
            "grand_total": {"amount": _m(sum((_d(i["amount"]) for i in invs), Decimal(0))),
                            "vat": _m(sum((_d(i["vat"]) for i in invs), Decimal(0))), "total": _m(total)},
            "invoices": invs, "warnings": warnings}


# ----------------------------------------------------------------------------------- Nepal Airlines Corporation (NAC)

NAC_BASIC = "Basic handling A319/A320 (MTOW 50,000-100,000 kg, after discounts)"
NAC_LINES = [
    (NAC_BASIC, ["NAC_BASIC_HANDLING"], False),
    ("Cargo normal", ["NAC_CARGO_GENERAL"], False),
    ("Cargo valuable", ["NAC_CARGO_VALUABLE"], False),
    ("Cargo dangerous goods", ["NAC_CARGO_DG"], False),
    ("Cargo perishable", ["NAC_CARGO_PERISHABLE"], False),
    ("Wheel chair", ["NAC_WCHR"], False),
    ("Tow within airport area", ["NAC_TOW"], False),
    ("Push back", ["NAC_PUSHBACK_EXTRA"], False),
    ("Trestle", ["NAC_TRESTLE_BIG"], False),
    ("Towbar", ["NAC_TOW_BAR"], False),
    ("Baggage offload", ["NAC_OFFLOAD_BAG"], False),
    ("Ambulift", ["NAC_AMBULIFT"], False),
    ("Potable water", ["NAC_POTABLE_WATER"], False),
    ("Fork lift 10 tons", ["NAC_FORKLIFT_10T"], False),
    ("Ramp transportation", ["NAC_RAMP_TRANSPORT"], False),
    ("Toilet truck", ["NAC_TOILET_TRUCK"], False),
    ("SF booth", ["NAC_SF_BOOTH"], False),
    ("Security certified personnel", ["NAC_SECURITY_PERSONNEL"], False),
    ("Manpower skilled", ["NAC_MP_SKILLED"], False),
    ("Passenger step mobile", ["NAC_PAX_STEP"], False),
    ("Manpower semi-skilled", ["NAC_MP_SEMI_SKILLED"], False),
]
NAC_NOTES = {NAC_BASIC: "NAC prints 2,200 a flight and takes the discounts (10% on basic, 15% on a one-leg flight) off "
                        "below Sub total A; the amount here is after them, as the agreement works it out per flight."}
# Printed name (tolerant of the scan's misreadings) -> the summary line
NAC_EXTRA = [
    (["WHEEL CHAIR"], "Wheel chair"), (["TOW WITHIN AIRPORT AREA"], "Tow within airport area"), (["PUSH BACK"], "Push back"),
    (["TRESTLE"], "Trestle"), (["TOWBAR"], "Towbar"), (["BAGGAGE OFFLOAD"], "Baggage offload"), (["AMBULIFT"], "Ambulift"),
    (["POTABLE WATER"], "Potable water"), (["FORK LIFT 10 TONS"], "Fork lift 10 tons"),
    (["RAMP TRANSPORTATION"], "Ramp transportation"), (["TOILET TRUCK"], "Toilet truck"), (["SF BOOTH"], "SF booth"),
    (["SECURITY CERTIFIED PERSONNEL", "SECURITY CERTIFIED PERSONEL"], "Security certified personnel"),
    (["MANPOWER-SKILLED"], "Manpower skilled"), (["PASSANGER STEP MOBILE", "PASSENGER STEP MOBILE"], "Passenger step mobile"),
    (["MANPOWER-SEMISKILLED"], "Manpower semi-skilled"),
    (["CARGO NORMAL"], "Cargo normal"), (["CARGO VALUABLE"], "Cargo valuable"),
    (["CARGO DANGEROUS GOODS"], "Cargo dangerous goods"), (["CARGO PERISHABLE"], "Cargo perishable"),
]
_OCR_ALT = {"1": "[1Il]", "0": "[0O]", "O": "[O0]", "I": "[I1l]", "L": "[Ll1]", "S": "[S5]"}


def _tolerant(name: str) -> str:
    """A printed name as a pattern that allows the scan's stray spaces and look-alike letters (POTA BLE, IO TONS)."""
    return r"\s*".join(_OCR_ALT.get(c, re.escape(c)) for c in name.replace(" ", ""))


_MON = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}


def _ocr_digits(s: str) -> str:
    return s.translate(str.maketrans({"I": "1", "l": "1", "i": "1", "O": "0", "o": "0", "S": "5", "s": "5"}))


def _nac_date(s: str) -> str:
    m = re.match(r"([0-9IlOoSs]{1,2})-?([A-Za-z0]{3})-?(\d{2,4})", s.strip())
    if not m:
        return ""
    mon = _MON.get(m.group(2).upper().replace("0", "O"))
    if not mon:
        return ""
    y = int(m.group(3)) % 100 + 2000
    try:
        return date(y, mon, int(_ocr_digits(m.group(1)))).isoformat()
    except ValueError:
        return ""


def _nac_clean(t: str) -> str:
    t = re.sub(r"\bUS[OD0]\b|\buso\b", "USD", t)
    t = t.replace("KOS", "KGS").replace("H0-", "HO-")
    t = re.sub(r"\b[I1l]\s?0%", "10%", t)
    return t


def _nac_invoice(t: str, warnings: list[str], extra: str = "") -> dict | None:
    """One tax invoice from its page's text. The lines are read from `t`; the heading and totals may also come from
    `extra` (a second reading of the same scan)."""
    hd = t + "\n" + extra
    no = re.search(r"INVOICE NO\.?\s*[:;]?\s*(HO-\d+)", hd)
    if not no:
        return None
    no = no.group(1)

    def first_date(pat: str) -> str:
        for m in re.finditer(pat, hd):
            v = _nac_date(m.group(1))
            if v:
                return v
        return ""
    bill_date = first_date(r"BILL\s*DATE[\s:;|]*(\S+)")
    due_date = first_date(r"DUE\s*DATE[\s:;|]*(\S+)")
    per = re.search(r"FLIGHTS DURING\s+([0-9IlOoSs]{1,2})\s*-\s*([0-9IlOoSs]{1,2})\s+([A-Z]{3})\s+(\d{4})", hd)
    p_from = p_to = None
    if per:
        y, mon = int(per.group(4)), _MON.get(per.group(3).upper(), 0)
        try:
            p_from, p_to = date(y, mon, int(_ocr_digits(per.group(1)))), date(y, mon, int(_ocr_digits(per.group(2))))
        except ValueError:
            p_from = p_to = None
    rows: list[dict] = []
    unit_re = r"(?:(?-i:[a-z'‘’,.;:]{1,3})\s+)?(?:(?P<qty>[\d,]+|[Il1])\s+)?(?P<unit>FLIGHTS|UNIT|KG\(S\))\s+\S{0,4}\s*USD\s+\(?(?P<rate>-?[\d,]+\.\d\d)\)?(?:\s+(?P<amt>[\d,]+\.\d\d))?"
    for m in re.finditer(r"(?P<name>MTOW\s*(?:Above\s*300000|[\dO]+\s*-\s*[\d]+\s*KGS(?:\s*\(CHT FLT\))?))\s+" + unit_re, t, re.I):
        name = re.sub(r"\s+", " ", m.group("name")).upper().replace("MTOW O", "MTOW 0").replace(" - ", "-").replace("-", " - ")
        name = re.sub(r"\s+", " ", name)
        rows.append({"name": name, "qty": m.group("qty") or "0", "unit": m.group("unit").upper(), "rate": m.group("rate"),
                     "printed": m.group("amt") or "", "kind": "mtow"})
    for names, line in NAC_EXTRA:
        pat = "|".join(_tolerant(n) for n in sorted(names, key=len, reverse=True))
        m = re.search(r"(?P<name>" + pat + r")\s+" + unit_re, t, re.I)
        if m:
            rows.append({"name": line.upper(), "qty": m.group("qty") or "0", "unit": m.group("unit").upper(), "rate": m.group("rate"),
                         "printed": m.group("amt") or "", "kind": "cargo" if line.startswith("Cargo") else "extra", "line": line})
    for r in rows:
        q = r["qty"]
        r["qty"] = "1" if q in ("I", "l") else q.replace(",", "")
        amt = _d(r["qty"]) * _d(r["rate"])
        if r["printed"] and (amt - _d(r["printed"])).copy_abs() >= CENT:
            warnings.append(f"NAC {no}: {r['name'].title()} reads {r['qty']} x {r['rate']} = {_m(amt)}, printed {r['printed']}: check the scan")
        r["amount"] = _m(amt)
    less = []
    for m in re.finditer(r"(\d+)%\s*DISC[^\n]*?(?P<qty>\d+|[Il])\s+FLIGHTS\s+\S{0,4}\s*USD\s+\(?-?(?P<rate>[\d,]+\.\d\d)\)?(?:\s*\((?P<amt>[\d,]+\.\d\d)\)?)?", t):
        q = "1" if m.group("qty") in ("I", "l") else m.group("qty")
        one_leg = "ONELEG" in m.group(0).upper() or "ONE LEG" in m.group(0).upper()
        label = (f"{m.group(1)}% DISC. ON ONELEG FLT (2,200*90%*{m.group(1)}%)" if one_leg
                 else f"{m.group(1)}% DISCOUNT ON BASIC GHSC (2,200*{m.group(1)}%)")
        amt = m.group("amt") or f"{_d(q) * _d(m.group('rate')):,.2f}"
        less.append({"label": label, "qty": q, "rate": m.group("rate"), "amount": amt, "one_leg": one_leg})
    sub_a = sum((_d(r["amount"]) for r in rows), Decimal(0))
    sub_b = sum((_d(x["amount"]) for x in less), Decimal(0))
    num = r"([\d,]+(?: [\d,]+)?\.\d\d)"
    sep = r"[\s:;|\[]*"
    taxable = re.search(r"Taxable Amount" + sep + num, hd)
    vat = re.search(r"Add\s*[1Il]\s?3\s*%\s*VAT" + sep + num, hd)
    total = re.search(r"Total A[mn]ount" + sep + num, hd)
    printed = {"taxable": taxable.group(1).replace(" ", ",") if taxable else "", "vat": vat.group(1).replace(" ", ",") if vat else "",
               "total": total.group(1).replace(" ", ",") if total else ""}
    if printed["taxable"] and printed["vat"] and not printed["total"]:
        printed["total"] = f"{_d(printed['taxable']) + _d(printed['vat']):,.2f}"
    if p_from:
        # NAC sometimes types the year wrong on the dates (15-Nov-20 on a November 2026 invoice)
        fixed = []
        for k in ("bill_date", "due_date"):
            v = locals()[k]
            if v and abs(int(v[:4]) - p_from.year) > 1:
                fixed.append(f"{k.replace('_', ' ')} printed as {date.fromisoformat(v):%d-%b-%y}")
                v = f"{p_from.year}{v[4:]}"
            if k == "bill_date":
                bill_date = v
            else:
                due_date = v
        if fixed:
            warnings.append(f"NAC {no}: " + ", ".join(fixed) + f": read as {p_from.year}")
    ok = bool(printed["taxable"]) and (sub_a - sub_b - _d(printed["taxable"])).copy_abs() < CENT
    if printed["taxable"] and not ok:
        warnings.append(f"NAC {no}: the lines read add up to {_m(sub_a - sub_b)} after discounts, the invoice's taxable amount is "
                        f"{printed['taxable']}: a line of the scan may be misread; check it")
    return {"no": no, "bill_date": bill_date, "due_date": due_date, "ok": ok,
            "from": p_from.isoformat() if p_from else "", "to": p_to.isoformat() if p_to else "",
            "rows": rows, "less": less, "sub_a": _m(sub_a), "sub_b": _m(sub_b), **printed,
            "name": "HIMALAYA AIRLINES (H9)" + (" - TIA" if "- TIA" in t else ""), "vat_no": "500040647"}


def _ocr_clean(t: str) -> str:
    t = re.sub(r"(\d)\. (\d\d)\b", r"\1.\2", t)           # 0. 10
    t = re.sub(r"(\d),(\d\d)(?![\d])", r"\1.\2", t)         # 27,00
    t = re.sub(r"\b(\d+)\.(?=\s)", r"\1", t)                 # 35653.
    t = t.replace("FLIGHTS”", "FLIGHTS").replace("uSD", "USD")
    return _nac_clean(t)


def _ocr_page(data: bytes, index: int) -> tuple[str, str]:
    """A scanned page read with tesseract twice: as one block (rows kept whole, for the lines) and by columns (for
    the totals and dates in the boxes)."""
    import subprocess

    import pypdfium2 as pdfium
    try:
        pdf = pdfium.PdfDocument(data)
        img = pdf[index].render(scale=300 / 72).to_pil().convert("L")
    except Exception:  # noqa: BLE001 - an unreadable page is read as empty
        return "", ""
    buf = io.BytesIO()
    img.save(buf, "PNG")
    out = []
    for psm in ("6", "4"):
        try:
            p = subprocess.run(["tesseract", "stdin", "stdout", "--psm", psm], input=buf.getvalue(), capture_output=True, timeout=120)
            out.append(_ocr_clean(p.stdout.decode("utf-8", "replace")))
        except (OSError, subprocess.SubprocessError):
            out.append("")
    return out[0], out[1]


def read_nac(data: bytes) -> dict:
    pdf = _pages(data)
    texts = [_nac_clean(p.extract_text() or "") for p in pdf.pages]
    joined = "\n".join(texts)
    if "Nepal Airlines" not in joined and "NEPAL AIRLINES" not in joined and "NAC" not in joined:
        raise ReadError("This is not a Nepal Airlines Corporation (NAC) invoice.")
    if len(joined.strip()) < 200:
        raise ReadError("This scan has no text to read: enter its lines in the template instead.")
    warnings: list[str] = []
    invoices = []
    for i, t in enumerate(texts):
        if "Settlement of Invoice" in t:
            continue
        w: list[str] = []
        inv = _nac_invoice(t, w)
        if inv is None or not inv["ok"]:
            # The scan's own text layer is often out of order or missing words: read the page again with OCR.
            ocr_lines, ocr_head = _ocr_page(data, i)
            w2: list[str] = []
            again = _nac_invoice(ocr_lines, w2, ocr_head)
            if again is not None and (inv is None or again["ok"] or len(again["rows"]) > len(inv["rows"])):
                inv, w = again, w2
        if inv is not None:
            warnings += w
            invoices.append(inv)
    if not invoices:
        raise ReadError("No NAC tax invoice (HO-…) was found in this PDF.")
    letter = None
    row_re = (r"(HO-\d+)\s+(\S+)\s+(\S+)[\s|]+HIMALAYA[\s\\]*AIRLINES\s+\$([\d,]+\.\d\d)\s+\$([\d,]+\.\d\d)\s+"
              r"\$([\d,]+\.\d\d)")
    for i, t in enumerate(texts):
        if "Settlement of Invoice" in t:
            ref = re.search(r"Ref:\s*(.+?)\s+Date:\s*(.+)", t)
            lp = re.search(r"for the period\s+(.+?\d{4})", t)
            found = list(re.finditer(row_re, t))
            if len(found) < len(invoices):
                ocr = "\n".join(_ocr_page(data, i))
                found = list({m.group(1): m for m in re.finditer(row_re, ocr)}.values()) or found
            rows = [{"no": m.group(1), "date": _nac_date(m.group(2)), "due": _nac_date(m.group(3)), "taxable": m.group(4),
                     "vat": m.group(5), "total": m.group(6)} for m in found]
            letter = {"ref": ref.group(1).strip() if ref else "", "date": ref.group(2).strip() if ref else "",
                      "period": lp.group(1) if lp else "", "rows": rows}
    # The bank guarantee NAC holds, as the invoice prints it
    guarantee = None
    g = re.search(r"Guaran\w*.{0,40}?NPR\s*([\dJIl ,.]+?)\s*valid\s*unt\S*?\s*(\d{1,2})\s*([A-Za-z][A-Za-z.]{1,3})\s*(\d{4})",
                  joined, re.I)
    if g:
        letters = re.sub(r"[^A-Z]", "", g.group(3).upper()).replace("V", "Y")[:3]
        mon = _MON.get(letters)
        if mon is None:
            near = [v for k, v in _MON.items() if sum(x == y for x, y in zip(k, letters)) >= 2]
            mon = near[0] if len(near) == 1 else None
        try:
            guarantee = date(int(g.group(4)), mon, int(g.group(2))) if mon else None
        except ValueError:
            guarantee = None
    # Two invoices over the same days: the flights there may be billed twice.
    dated = sorted((i for i in invoices if i["from"]), key=lambda i: (i["from"], i["to"]))
    for a, b in zip(dated, dated[1:]):
        if b["from"] <= a["to"]:
            warnings.append(f"NAC {a['no']} ({a['from'][8:]}-{a['to'][8:]}) and {b['no']} ({b['from'][8:]}-{b['to'][8:]}) both "
                            f"say they cover {b['from'][8:]}-{min(a['to'], b['to'])[8:]} {date.fromisoformat(b['from']):%b}: "
                            f"check the flights are not billed twice")
    blocks = []
    for inv in invoices:
        items: dict[str, list[Decimal]] = {}
        for r in inv["rows"]:
            if _d(r["amount"]) == 0 and _d(r["qty"]) == 0:
                continue
            if r["kind"] == "mtow":
                line = NAC_BASIC if "50000" in r["name"] and "100000" in r["name"] else f"Basic handling, {r['name'].title()}"
            else:
                line = r["line"]
            q, a = items.get(line, [Decimal(0), Decimal(0)])
            # a charter flight counts once with the 50-100 t flights (its own line carries the 30% on top)
            items[line] = [q + _d(r["qty"]), a + _d(r["amount"])]
        if inv["less"]:
            q, a = items.get(NAC_BASIC, [Decimal(0), Decimal(0)])
            items[NAC_BASIC] = [q, a - sum((_d(x["amount"]) for x in inv["less"]), Decimal(0))]
        p_from = date.fromisoformat(inv["from"]) if inv["from"] else None
        if p_from is None:
            warnings.append(f"NAC {inv['no']}: the period (FLIGHTS DURING …) could not be read")
            continue
        blocks.append(_block(inv["no"], p_from, [_item(k, q, a) for k, (q, a) in items.items()],
                             date.fromisoformat(inv["to"]) if inv["to"] else None))
    if not blocks:
        raise ReadError("The NAC invoice period could not be read from the scan.")
    p_from = min(i["from"] for i in invoices if i["from"])
    p_to = max(i["to"] for i in invoices if i["to"])
    total = sum((_d(i["total"]) for i in invoices), Decimal(0))
    return {"invoice_no": "/".join(i["no"] for i in invoices)[:60], "invoice_date": max(i["bill_date"] for i in invoices),
            "period_from": p_from, "period_to": p_to, "summary": [], "flights": blocks,
            "grand_total": {"amount": _m(sum((_d(i["taxable"]) for i in invoices), Decimal(0))),
                            "vat": _m(sum((_d(i["vat"]) for i in invoices), Decimal(0))), "total": _m(total)},
            "invoices": invoices, "letter": letter, "warnings": warnings,
            "guarantee_until": guarantee.isoformat() if guarantee else None,
            "guarantee_text": ("Bank guarantee NPR " + re.sub(r"[\s]", "", _ocr_digits(g.group(1))).rstrip(".")) if g and guarantee else ""}
