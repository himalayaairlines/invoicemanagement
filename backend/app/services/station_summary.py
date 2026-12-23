"""Station summary: the flight log of the dates chosen, laid out like the handling agent's invoice summary, beside the
agent's own invoice uploaded for those dates, line by line with the difference and why.

Each station's invoice has its own layout (FORMATS): which reader reads the uploaded file, what each invoice line is
called, which system services it is made of, and which lines the invoice splits by aircraft type. A station without
a format still gets the system summary (the services by name); its invoice can be uploaded once its layout is added.
"""
from __future__ import annotations

import calendar
import io
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import FlightLog, Station, SummaryNote, SummaryUpload, User
from openpyxl import load_workbook

from . import costing

CENT = Decimal("0.01")
KIND_LABEL = {"AIRPORT": "Airport invoice", "GROUND_HANDLING": "Ground handling invoice"}


from .more_readers import (DACO_LINES, DACO_NOTES, NAC_LINES, NAC_NOTES, SGS_LINES, SGS_NOTES, ReadError,  # noqa: E402
                           read_daco, read_nac, read_sgs)


def _d(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


def _m(v: Decimal) -> str:
    return f"{v.quantize(CENT):f}"


def _q(v: Decimal) -> str:
    return f"{v.normalize():f}" if v == v.to_integral() else f"{v.quantize(Decimal('0.001')).normalize():f}"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _flight(s: str) -> str:
    return re.sub(r"\s", "", s or "").upper()


# ------------------------------------------------------------------------------------------------- dnata, Dubai

def read_dnata(data: bytes) -> dict:
    """dnata's invoice: page 1 is the summary (description, quantity, A/C type, rate, amount, VAT, total); the
    attachment lists each turnaround (flight in / out, STA / STD, type, pax) with its items."""
    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = [p.extract_text(x_tolerance=1) or "" for p in pdf.pages]
    except Exception:
        raise ReadError("The PDF could not be read.") from None
    text = "\n".join(pages)
    if "dnata" not in text.lower() and "DXBPHI" not in text and "EVENT TYPE: FLIGHT" not in text:
        raise ReadError("This is not a dnata invoice (no invoice number or flight attachment was found).")
    number = re.search(r"Tax Invoice Number:\s*(\S+)", text) or re.search(r"INVOICE NO:\s*(\S+)", text)
    inv_date = re.search(r"Invoice Date:\s*(\d{2}/\d{2}/\d{4})", text)
    money = r"([\d,]+\.\d{2})"
    summary = []
    grand = None
    for line in pages[0].splitlines():
        m = re.match(rf"^(.+?)\s+{money}\s+(?:([A-Z]\d{{3}}[A-Z]?)\s+)?{money}\s+{money}\s+{money}\s+{money}$", line.strip())
        if m and not line.startswith("Grand Total"):
            summary.append({"description": m.group(1).strip(), "qty": _q(_d(m.group(2))), "type": m.group(3) or "",
                            "rate": _m(_d(m.group(4))), "amount": _m(_d(m.group(5))), "vat": _m(_d(m.group(6))), "total": _m(_d(m.group(7)))})
        g = re.match(rf"^Grand Total \(\w+\):\s*{money}\s+{money}\s+{money}", line.strip())
        if g:
            grand = {"amount": _m(_d(g.group(1))), "vat": _m(_d(g.group(2))), "total": _m(_d(g.group(3)))}
    names = sorted({s["description"] for s in summary}, key=len, reverse=True)

    flights: list[dict] = []
    cur: dict | None = None
    item: dict | None = None
    for page in pages[1:]:
        for raw in page.splitlines():
            line = raw.strip()
            h = re.match(r"FLIGHT IN:\s*(H9\s*\d+)?\s*FLIGHT OUT:\s*(H9\s*\d+)?.*?TYPE IN:\s*(\S+)?.*?PAX IN:\s*(\d+)?", line)
            if h:
                cur = {"flight_in": _flight(h.group(1)), "flight_out": _flight(h.group(2)), "type": h.group(3) or "",
                       "pax_in": int(h.group(4)) if h.group(4) else None, "items": [], "total": None}
                flights.append(cur)
                item = None
                continue
            if cur is None:
                continue
            s = re.match(r"STA:\s*(\d{2}\.\d{2}\.\d{4})\s+(\d{2}:\d{2})?\s*STD:\s*(\d{2}\.\d{2}\.\d{4})?\s*(\d{2}:\d{2})?.*?(?:TYPE OUT:\s*(\S+))?.*?(?:PAX OUT:\s*(\d+))?$", line)
            if s and line.startswith("STA"):
                cur["sta"] = datetime.strptime(f"{s.group(1)} {s.group(2) or '00:00'}", "%d.%m.%Y %H:%M").isoformat(timespec="minutes")
                if s.group(3):
                    cur["std"] = datetime.strptime(f"{s.group(3)} {s.group(4) or '00:00'}", "%d.%m.%Y %H:%M").isoformat(timespec="minutes")
                cur["type"] = cur["type"] or (s.group(5) or "")
                cur["pax_out"] = int(s.group(6)) if s.group(6) else None
                continue
            a = re.match(r"ATA:\s*(\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2})?\s*(?:ATD:\s*(\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}))?", line)
            if a and line.startswith("ATA"):
                if a.group(1):
                    cur["ata"] = datetime.strptime(a.group(1), "%d.%m.%Y %H:%M").isoformat(timespec="minutes")
                if a.group(2):
                    cur["atd"] = datetime.strptime(a.group(2), "%d.%m.%Y %H:%M").isoformat(timespec="minutes")
                continue
            t = re.match(rf"Flight Total:\s*{money}", line)
            if t:
                cur["total"] = _m(_d(t.group(1)))
                item = None
                continue
            i = re.match(rf"^(\d{{5}})\s+(.+?)\s+{money}\s+(Per\s+\w+)\s+{money}\s+{money}\s+{money}\s+{money}$", line)
            if i:
                item = {"no": i.group(1), "start": i.group(2).strip(), "qty": _q(_d(i.group(3))), "unit": i.group(4),
                        "rate": _m(_d(i.group(5))), "amount": _m(_d(i.group(6))), "vat": _m(_d(i.group(7))), "remark": ""}
                cur["items"].append(item)
                continue
            if item is not None and line and not line.startswith(("INVOICE NO", "NO.", "SINGLEPRICE", "(AED)", "Flight and Service", "Total:")):
                item["_more"] = (item.get("_more", "") + " " + line).strip()
    # The full description of each item: the summary line it starts; what is left after the name is a remark.
    warnings: list[str] = []
    for f in flights:
        for it in f["items"]:
            more = it.pop("_more", "")
            whole = f"{it['start']} {more}".strip()
            name = next((n for n in names if _norm(whole).startswith(_norm(n))), None) \
                or next((n for n in names if _norm(n).startswith(_norm(it["start"]))), None)
            if name is None:
                name = it["start"]
                warnings.append(f"{f['flight_in']}/{f['flight_out']} {f.get('sta', '')[:10]}: item {it['no']} '{it['start']}' is not on the summary page")
            it["description"] = name
            # What follows the name and the unit's second word ("hour", "charges") is the remark, e.g. "SEQ 47/1PC NO SHOW".
            rest = more
            for word in re.findall(r"\S+", name[len(it["start"]):] if _norm(name).startswith(_norm(it["start"])) else ""):
                rest = rest.replace(word, "", 1)
            if it["unit"] == "Per half" and re.match(r"^\s*hour\b", rest):
                it["unit"] = "Per half hour"
            rest = re.sub(r"^\s*hour\b", "", rest.strip()).strip()
            it["remark"] = rest
            del it["start"]
    if not flights and not summary:
        raise ReadError("No summary lines and no flights were found in this dnata invoice.")
    days = [f["sta"][:10] for f in flights if f.get("sta")]
    month = re.search(r"month of (\w+),\s*(\d{4})", text)
    if days:
        period = (min(days), max(days))
    elif month:
        first = datetime.strptime(f"1 {month.group(1)} {month.group(2)}", "%d %B %Y").date()
        period = (first.isoformat(), first.isoformat())
    else:
        raise ReadError("The invoice's dates could not be found.")
    # The attachment against the summary page: each line's quantity and amount.
    att: dict[tuple, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for f in flights:
        for it in f["items"]:
            k = (it["description"], f["type"] if it["description"] in _typed_names(summary) else "")
            att[k][0] += _d(it["qty"])
            att[k][1] += _d(it["amount"])
    for s in summary:
        q, a = att.get((s["description"], s["type"]), [Decimal(0), Decimal(0)])
        if (q, a) != (_d(s["qty"]), _d(s["amount"])):
            warnings.append(f"{s['description']} {s['type']}: the summary page says {s['qty']} / {s['amount']}, "
                            f"the flight attachment adds up to {_q(q)} / {_m(a)}")
    return {"invoice_no": number.group(1) if number else "", "invoice_date": inv_date.group(1) if inv_date else "",
            "period_from": period[0], "period_to": period[1], "summary": summary, "grand_total": grand,
            "flights": flights, "warnings": warnings}


def _typed_names(summary: list[dict]) -> set[str]:
    return {s["description"] for s in summary if s["type"]}


# Dubai, dnata: the invoice's line names and the services of the agreement they are made of.
DNATA_LINES = [
    ("Turnaround handling", ["DN_TURN_A319", "DN_TURN_A320"], True),
    ("Economic Surcharge", ["DN_ECON_A319", "DN_ECON_A320"], True),
    ("ACU Mobile", ["DN_ACU_NB"], False),
    ("Additional Counter", ["DN_CHECKIN_ADDL"], False),
    ("Additional Crew Transport", ["DN_CREW_BUS"], False),
    ("Airside offloading of Baggage - Stand-by / Offloaded / Reloaded", ["DN_BAG_STANDBY"], False),
    ("Baggage Reconciliation System charges", ["DN_BRS"], False),
    ("Extended Ground Time Charge 1 Hour (15%)", ["DN_GROUNDED"], True),
    ("GPU connection - Aerobridge / Pit", ["DN_FIXED_GPU_SUPPORT"], False),
    ("Mobile GPU", ["DN_GPU_NB"], False),
    ("Inadmissable Pax handling", ["DN_INAD"], False),
    ("Late Arrival Charge 121 - 240 mins (40%)", ["DN_LATE_121"], True),
    ("Late Arrival Charge 16 - 59 mins (10%)", ["DN_LATE_16"], True),
    ("Late Arrival Charge 241 mins or more (50%)", ["DN_LATE_241"], True),
    ("Late Arrival Charge 60 - 120 mins (30%)", ["DN_LATE_60"], True),
    ("Left behind baggage handling at airside", ["DN_LEFT_BEHIND"], False),
    ("Meals for Inadmissible Passengers", ["DN_INAD_MEAL"], False),
    ("Unaccompanied Minor", ["DN_UMNR"], False),
    ("Use of handling company world tracer two letter code", ["DN_WORLDTRACER"], False),
    ("Wheelchair Service", ["DN_WCHR_PSM"], False),
    ("Wheelchair Service Last Minute Request", ["DN_WCHR_NO_PSM"], False),
]
# Why a line can differ, where the agreement explains it.
DNATA_NOTES = {
    "Economic Surcharge": "The economic (fuel) surcharge, Appendix 3: 1% to 10% of basic handling by the UAE fuel price, "
                          "held per flight as dnata bills it (A319 305.84, A320 326.52 from November 2026). The invoice "
                          "charges {pct} of the turnaround.",
}

# ------------------------------------------------------------------------------------------------- Biman, Dhaka

# Biman's handwritten "Aircraft handling charges form (non ICH)", one per flight. Handwriting can't be read reliably,
# so each page is shown beside its flight's lines, filled in from the flight log; the administrator corrects what the
# form says differently and confirms it. Until confirmed, a form is not counted.
BIMAN_LINES = [
    ("Basic Ground Handling Charge", ["BG_TURN"], False),
    ("DCS", ["BG_DCS"], False),
    ("Pax step", ["BG_PAX_STEP"], False),
    ("Ramp coach", ["BG_RAMP_COACH"], False),
    ("Head set", ["BG_HEADSET"], False),
    ("B/PASS (boarding pass)", ["BG_BOARDING_PASS"], False),
    ("B/TAG (baggage tag)", ["BG_BAG_TAG"], False),
    ("WCHR", ["BG_WCHR"], False),
    ("Air start", ["BG_AIR_START"], False),
    ("Extra tow bar", ["BG_TOW_BAR"], False),
    ("Extra push back", ["BG_PUSHBACK"], False),
    ("Flight deck communication", ["BG_FLIGHT_DECK"], False),
]
BIMAN_NOTES: dict[str, str] = {}
# The lines Biman usually writes, at the rates on its forms: a page with no flight in the log starts from these.
BIMAN_TEMPLATE = [("Basic Ground Handling Charge", "1", "2200"), ("DCS", "0", "0.80"), ("Pax step", "0", "90"), ("Ramp coach", "0", "150"),
                  ("Head set", "1", "136"), ("B/PASS (boarding pass)", "0", "0.05"), ("B/TAG (baggage tag)", "0", "0.06")]


# Biman's typed monthly bill (Dhaka): the covering letter, then a row per flight with a column per charge.
BIMAN_BILL_COLUMNS = [("BASIC", "Basic Ground Handling Charge"), ("DCS", "DCS"), ("HEAD", "Head set"), ("PAX STEP", "Pax step"),
                      ("RAMP", "Ramp coach"), ("WCHR", "WCHR"), ("AIR", "Air start"), ("TOW", "Extra tow bar"), ("PUSH", "Extra push back"),
                      ("B/PASS", "B/PASS (boarding pass)"), ("B/TAG", "B/TAG (baggage tag)"), ("TOTAL", "total")]


def read_biman_bill(data: bytes) -> dict:
    """Biman's typed ground handling bill: a row per flight (flight, date, bill form, registration, pax, type) and the
    charges in columns, placed by where each figure sits under its heading. Quantities from Biman's own rates."""
    import pdfplumber
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception:
        raise ReadError("The PDF could not be read.") from None
    text = "\n".join((pg.extract_text() or "") for pg in pdf.pages)
    if "GROUND HANDLING BILL" not in text.upper() or "BILL FORM" not in text.upper().replace("\n", " "):
        raise ReadError("This is not Biman's typed ground handling bill.")
    rates = {name: Decimal(rate) for name, _, rate in BIMAN_TEMPLATE}
    flights, warnings = [], []
    col_sum: dict[str, Decimal] = defaultdict(Decimal)
    total_row = None
    for pg in pdf.pages:
        words = pg.extract_words()
        heads = [w for w in words if w["text"] in ("BASIC", "DCS", "HEAD", "STEP", "RAMP", "WCHR", "AIR", "TOW", "PUSH", "B/PASS", "B/TAG", "TOTAL")
                 and any(x["text"] == "SL" and abs(x["top"] - w["top"]) < 12 for x in words)]
        if not heads:
            continue
        # Each column starts a little left of its heading (the "$" sign sits there).
        starts = sorted((w["x0"] - 14, {"STEP": "PAX STEP"}.get(w["text"], w["text"])) for w in heads)
        head_bottom = max(w["bottom"] for w in words if w["text"] in ("CHARGE", "COACH", "SL", "BASIC")) + 1

        def column(x: float) -> str | None:
            name = None
            for x0, n in starts:
                if x >= x0:
                    name = n
            return name

        lines: dict[int, list[dict]] = defaultdict(list)
        for w in words:
            if w["top"] > head_bottom:
                lines[round(w["top"] / 4)].append(w)
        merged: list[list[dict]] = []
        for k in sorted(lines):
            if merged and abs(merged[-1][0]["top"] - lines[k][0]["top"]) < 4:
                merged[-1].extend(lines[k])
            else:
                merged.append(list(lines[k]))
        for row in merged:
            row.sort(key=lambda w: w["x0"])
            texts = [w["text"] for w in row]
            values: dict[str, Decimal] = {}
            i = 0
            while i < len(row):
                if row[i]["text"] == "$":
                    col = column(row[i]["x0"] + 14)
                    j, piece = i + 1, ""
                    while j < len(row) and row[j]["text"] != "$":
                        piece += row[j]["text"]
                        j += 1
                    if col and re.fullmatch(r"[\d,]+\.\d{2}", piece):
                        values[col] = _d(piece)
                    i = j
                else:
                    i += 1
            if texts and texts[0] == "Total":
                total_row = values
                continue
            if len(texts) < 7 or not re.fullmatch(r"\d+", texts[0]) or not re.fullmatch(r"H9\s?\d+", texts[1]):
                continue
            day = datetime.strptime(texts[2], "%d.%m.%y").date()
            items, tot = [], Decimal(0)
            pax = int(texts[5]) if re.fullmatch(r"\d+", texts[5]) else 0
            for key, name in BIMAN_BILL_COLUMNS[:-1]:
                amount = values.get(key)
                if not amount:
                    continue
                rate = rates.get(name)
                qty = (amount / rate).quantize(Decimal("0.01")) if rate else Decimal(1)
                if qty == qty.to_integral_value():
                    qty = qty.to_integral_value()
                items.append({"no": "", "description": name, "qty": _q(qty), "unit": "", "rate": _m(amount / qty) if qty else _m(amount),
                              "amount": _m(amount), "vat": "0.00", "remark": ""})
                col_sum[key] += amount
                tot += amount
            if values.get("TOTAL") is not None and tot != values["TOTAL"]:
                warnings.append(f"{texts[1]} {day:%d %b}: the charges add up to {_m(tot)}, the row's total is {_m(values['TOTAL'])}")
            col_sum["TOTAL"] += values.get("TOTAL", tot)
            flights.append({"flight_in": "", "flight_out": _flight(texts[1]), "type": texts[6], "reg": texts[4].replace("-", ""),
                            "serial": texts[3], "std": day.isoformat(), "atd": None, "pax_in": None, "pax_out": pax,
                            "items": items, "total": _m(values.get("TOTAL", tot))})
    pdf.close()
    if not flights:
        raise ReadError("No flight rows were found in Biman's bill.")
    if total_row:
        for key, _ in BIMAN_BILL_COLUMNS:
            if key in total_row and (total_row[key] - col_sum.get(key, Decimal(0))).copy_abs() > Decimal("0.005"):
                warnings.append(f"{key}: the flights add up to {_m(col_sum.get(key, Decimal(0)))}, the Total row says {_m(total_row[key])}")
    month = re.search(r"FOR THE MONTH OF\s+([A-Z]+)\s+(\d{4})", text.upper())
    days = sorted(f["std"] for f in flights)
    if month:
        first = datetime.strptime(f"1 {month.group(1)} {month.group(2)}", "%d %B %Y").date()
        p_from, p_to = first.isoformat(), date(first.year, first.month, calendar.monthrange(first.year, first.month)[1]).isoformat()
    else:
        p_from, p_to = days[0], days[-1]
    ref = re.search(r"REF:\s*(\S+)", text)
    when = re.search(r"Date:\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})", text)
    grand = _m(total_row["TOTAL"]) if total_row and "TOTAL" in total_row else _m(col_sum["TOTAL"])
    letter = re.search(r"Ground Handling Bill USD \$\s*([\d,]+\.\d{2})", text)
    if letter and _d(letter.group(1)) != _d(grand):
        warnings.append(f"The letter says USD {letter.group(1)}, the table's total is {grand}")
    return {"invoice_no": ref.group(1) if ref else "", "invoice_date": when.group(1) if when else "", "period_from": p_from, "period_to": p_to,
            "summary": [], "grand_total": {"amount": grand, "vat": "0.00", "total": grand}, "flights": flights, "typed_bill": True,
            "warnings": warnings}


def read_form_pages(data: bytes) -> dict:
    """The scanned forms, one picture per page."""
    import pypdfium2 as pdfium
    try:
        pdf = pdfium.PdfDocument(data)
    except Exception:
        raise ReadError("The PDF could not be read.") from None
    pages = []
    for i in range(len(pdf)):
        img = pdf[i].render(scale=1.6).to_pil().convert("RGB")
        out = io.BytesIO()
        img.save(out, "JPEG", quality=72, optimize=True)
        pages.append(out.getvalue())
    if not pages:
        raise ReadError("The PDF has no pages.")
    return {"pages": pages}


def prefill_forms(db: Session, station: Station, kind: str, date_from: date, date_to: date, n: int) -> tuple[list[dict], list[str]]:
    """One form per page, in date order: page 1 is the first departure of the dates chosen, page 2 the next ... Each
    is filled in from that flight's log and waits for the administrator to check it against the page."""
    fmt = FORMATS[(station.code, kind)]
    code_line = {c: name for name, codes, _ in fmt["lines"] for c in codes}
    logs = db.execute(select(FlightLog).where(FlightLog.station_id == station.id, FlightLog.route_from == station.code,
                                              FlightLog.operating_date >= date_from, FlightLog.operating_date <= date_to)
                      .order_by(FlightLog.operating_date, FlightLog.scheduled_at, FlightLog.flight_number)).scalars().all()
    book = costing.RateBook(db, station.id, date_from, date_to, include_drafts=True) if logs else None
    kinds = _kinds_of(book)
    forms = []
    for i in range(n):
        log = logs[i] if i < len(logs) else None
        items = []
        if log is not None:
            for g in costing.cost_flight(book, log)["by_contract"]:
                if kinds.get(g["contract"]) != kind:
                    continue
                for ln in g["lines"]:
                    q, a = Decimal(ln["chargeable"]), Decimal(ln["amount"])
                    items.append({"description": code_line.get(ln["service_code"], ln["service"]), "qty": _q(q),
                                  "rate": _m(a / q) if q else "0.00", "amount": _m(a)})
        if log is None and fmt.get("template"):
            items = [{"description": d, "qty": q, "rate": f"{Decimal(r):.2f}", "amount": _m(Decimal(q) * Decimal(r))} for d, q, r in fmt["template"]]
        forms.append({"page": i + 1, "status": "PREFILLED", "serial": "", "flight_in": "", "flight_out": _flight(log.flight_number) if log else "",
                      "reg": (log.aircraft_reg or "") if log else "", "type": (log.aircraft_type or "") if log else "",
                      "std": f"{log.operating_date.isoformat()}T00:00" if log else None,
                      "items": items, "form_total": None, "remark": ""})
    notes = []
    if len(logs) != n:
        notes.append(f"{n} form(s) uploaded and {len(logs)} {station.code} departure(s) in the flight log from {date_from:%d %b} to "
                     f"{date_to:%d %b}: the forms were matched in date order. Check each form's date and flight.")
    return forms, notes


def form_checks(form: dict) -> list[str]:
    """A confirmed form: each line's quantity x rate, and the lines against the total written on the form."""
    out = []
    total = Decimal(0)
    for it in form["items"]:
        q, r, a = _d(it["qty"]), _d(it["rate"]), _d(it["amount"])
        total += a
        if (q * r).quantize(CENT) != a.quantize(CENT):
            out.append(f"{it['description']}: {_q(q)} x {_m(r)} = {_m(q * r)}, the form says {_m(a)}")
    if form.get("form_total") not in (None, "") and total.quantize(CENT) != _d(form["form_total"]).quantize(CENT):
        out.append(f"The lines add up to {_m(total)}, the total written on the form is {_m(_d(form['form_total']))}")
    return out



# ------------------------------------------------------------------------------------------------- Doha: MATAR and QAS

def _pdf_pages(data: bytes, tol: float | None = None) -> list[str]:
    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return [(p.extract_text(x_tolerance=tol) if tol else p.extract_text()) or "" for p in pdf.pages]
    except Exception:
        raise ReadError("The PDF could not be read.") from None


MATAR_COLUMNS = ("transfer", "transit", "pax", "Landing Fee", "Parking Charge", "Aerobridge Usage Charge", "GPU Usage Charge",
                 "ACU Usage Charge", "FEGP Usage Charge", "Airport Development Fees", "Passenger Facility Charges",
                 "Passenger Safety & Security Fees", "total")
# What one unit costs where the statement gives only the amount: the stand equipment is charged per block.
MATAR_BLOCK = {"Aerobridge Usage Charge": Decimal("530"), "GPU Usage Charge": Decimal("610"), "ACU Usage Charge": Decimal("610"),
               "FEGP Usage Charge": Decimal("610")}
MATAR_PER_PAX = ("Airport Development Fees", "Passenger Facility Charges", "Passenger Safety & Security Fees")


def read_matar(data: bytes) -> dict:
    """MATAR's billing statement (ADF, PFC, PSSF, landing, parking, PLB, GPU, ACU, FEGP): a row per departure with
    the charges in columns, the total row, and the tax invoice page with one line per charge."""
    pages = _pdf_pages(data)
    text = "\n".join(pages)
    if "Billing Statement" not in text or "ADF" not in text:
        raise ReadError("This is not MATAR's billing statement (ADF, PFC, PSSF, Landing ... Billing Statement).")
    num = r"(-|[\d,]+\.\d{2})"
    flights, warnings = [], []

    def joined(line: str) -> str:
        """The statement's numbers are sometimes split ("2 0,001.00", "1 .00"): a piece without decimals joins the next."""
        out: list[str] = []
        for tok in line.split():
            if out and re.fullmatch(r"[\d,]+", out[-1]) and re.fullmatch(r"[\d,]*\.\d{2}|[\d,]+\.\d{2}", tok) and len(out) > 4:
                out[-1] += tok
            else:
                out.append(tok)
        return " ".join(out)

    text = "\n".join(joined(l) if re.match(r"^(\d{2}/\d{2}/\d{4}|Total \(QAR\))", l) else l for l in text.splitlines())
    for m in re.finditer(rf"^(\d{{2}}/\d{{2}}/\d{{4}})\s+(\d{{2}}:\d{{2}})(\S+)\s+(H9\s?\d+)\s+(\S+)\s+" + r"\s+".join([num] * 13) + r"\s*$",
                         text, re.M):
        vals = [Decimal(0) if v == "-" else _d(v) for v in m.groups()[5:]]
        col = dict(zip(MATAR_COLUMNS, vals))
        day = datetime.strptime(m.group(1), "%d/%m/%Y").date()
        reg = m.group(3) if m.group(3).startswith("9N") else "9" + m.group(3)
        items = []
        for name in MATAR_COLUMNS[3:12]:
            amount = col[name]
            if not amount:
                continue
            if name in MATAR_PER_PAX:
                qty = col["pax"]
            elif name in MATAR_BLOCK:
                qty = (amount / MATAR_BLOCK[name]).quantize(Decimal("0.001"))
            else:
                qty = Decimal(1)
            items.append({"no": "", "description": name, "qty": _q(qty), "unit": "", "rate": _m(amount / qty) if qty else _m(amount),
                          "amount": _m(amount), "vat": "0.00", "remark": ""})
        if sum(_d(i["amount"]) for i in items) != col["total"]:
            warnings.append(f"{m.group(4)} {day:%d %b}: the charges add up to {_m(sum(_d(i['amount']) for i in items))}, the row's total is {_m(col['total'])}")
        flights.append({"flight_in": _flight(m.group(4)), "flight_out": "", "type": "", "reg": reg,
                        "std": f"{day.isoformat()}T{m.group(2)}", "atd": f"{day.isoformat()}T{m.group(2)}", "pax_in": None,
                        "pax_out": int(col["pax"]), "transfer": int(col["transfer"]), "transit": int(col["transit"]), "service": m.group(5),
                        "items": items, "total": _m(col["total"])})
    if not flights:
        raise ReadError("No flight rows were found in MATAR's billing statement.")
    total_row = re.search(r"Total \(QAR\)\s+" + r"\s+".join([num] * 13), text)
    grand = _m(_d(total_row.group(13))) if total_row else None
    if grand and _d(grand) != sum(_d(f["total"]) for f in flights):
        warnings.append(f"The rows add up to {_m(sum(_d(f['total']) for f in flights))}, the statement's total is {grand}")
    period = re.search(r"From\s+(\d{1,2})-(\d{1,2})\s+(\w{3})\s+(\d{4})", text)
    doc = re.search(r"Doc No:\s*(\S+)", text)
    inv_date = re.search(r"Date:\s*(\d{1,2}-[A-Za-z]{3}-\d{2,4})", text)
    days = [f["std"][:10] for f in flights]
    if period:
        mon = datetime.strptime(f"1 {period.group(3)} {period.group(4)}", "%d %b %Y")
        p_from = date(mon.year, mon.month, int(period.group(1))).isoformat()
        p_to = date(mon.year, mon.month, int(period.group(2))).isoformat()
    else:
        p_from, p_to = min(days), max(days)
    return {"invoice_no": doc.group(1) if doc else "", "invoice_date": inv_date.group(1) if inv_date else "", "period_from": p_from,
            "period_to": p_to, "summary": [], "grand_total": {"amount": grand, "vat": "0.00", "total": grand} if grand else None,
            "flights": flights, "warnings": warnings}


def read_dxb_airport(data: bytes) -> dict:
    """Dubai Airports: one PDF holding several tax invoices (PFC, PSSF, API, landing and parking, PSC), each with
    its detail report: a row per departure (PFC, PSSF, PSC), per movement (API) or per turnaround (landing and
    parking: arrival and departure with the parking time). Read into one block per flight: the arrival with its
    landing, parking and API; the departure with its passenger charges and API."""
    pages = _pdf_pages(data)
    text = "\n".join(pages)
    if "Dubai Airports" not in text or "Tax Invoice" not in text:
        raise ReadError("This is not a Dubai Airports invoice.")
    rng = re.search(r"Date Range\s*:\s*(\d{2})-([A-Z]{3})-(\d{4}).*?To\s*:\s*(\d{2})-([A-Z]{3})-(\d{4})", text)
    if not rng:
        raise ReadError("The invoice period (Date Range) was not found.")
    p_from = datetime.strptime(f"{rng.group(1)}-{rng.group(2)}-{rng.group(3)}", "%d-%b-%Y").date()
    p_to = datetime.strptime(f"{rng.group(4)}-{rng.group(5)}-{rng.group(6)}", "%d-%b-%Y").date()
    money = r"([\d,]+\.\d{2})"
    warnings: list[str] = []

    def when(dd: str, mm: str, hm: str) -> str:
        y = p_from.year - 1 if int(mm) == 12 and p_from.month == 1 else p_from.year
        return f"{y}-{mm}-{dd}T{hm}"

    def fl(x: str) -> str:
        return "H9" + re.sub(r"\D", "", x)

    # The tax invoices: number, lines (particulars, amount) and the invoice total, in the PDF's order.
    invoices = []
    for part in re.split(r"(?=Dubai Airports Corporation)", text):
        no = re.search(r"Invoice Number\s+(\d+)", part)
        if not no:
            continue
        lines = [(re.sub(r"\s*-?\s*T(?:erminal\s*)?2\b", "", m.group(1).strip()).strip(), _d(m.group(3)))
                 for m in re.finditer(rf"^(.+?)\s+1\s+{money}\s+{money}\s+(?:\d+%\s+)?[\d,]+\.\d{{2}}\s+{money}$", part, re.M)]
        sub = re.search(rf"Subtotal\s+{money}", part)
        invoices.append({"no": no.group(1), "lines": lines, "subtotal": _d(sub.group(1)) if sub else None})
    inv_date = re.search(r"Invoice Date\s+(\S+)", text)
    if not invoices:
        raise ReadError("No tax invoice was found in the file.")

    # One block per turnaround (from the landing and parking report: arrival and departure), else per flight, keyed
    # by the departure (Dubai bills a period by the departure's time).
    blocks: list[dict] = []
    by_time: dict[tuple[str, str], dict] = {}

    def new_block(fin: str, fout: str, ata: str | None, atd: str | None, reg: str) -> dict:
        b = {"key_time": True, "flight_in": fin, "flight_out": fout, "type": "A320", "reg": reg, "sta": None if atd else ata, "ata": ata,
             "std": atd, "atd": atd, "pax_in": None, "pax_out": None, "items": [], "total": None}
        blocks.append(b)
        if ata:
            by_time[(fin, ata)] = b
        if atd:
            by_time[(fout, atd)] = b
        return b

    def find(flight: str, t: str, side: str, reg: str) -> dict:
        return by_time.get((flight, t)) or new_block(flight if side == "in" else "", flight if side == "out" else "",
                                                     t if side == "in" else None, t if side == "out" else None, reg)

    def add(b: dict, name: str, qty: Decimal, amount: Decimal) -> None:
        b["items"].append({"no": "", "description": name, "qty": _q(qty), "unit": "", "rate": _m(amount / qty) if qty else _m(amount),
                           "amount": _m(amount), "vat": "0.00", "remark": ""})

    def section(title: str) -> str:
        return "\n".join(pg for pg in pages if title in pg)

    def shares(names: list[str]) -> dict[str, Decimal]:
        """How a detail report's amount splits between the tax invoice's lines (PSC 45 / DCAA 15 / DIWAN 15; API MOF 4 / DOF 1)."""
        got = {n: a for inv in invoices for n, a in inv["lines"] if n in names}
        tot = sum(got.values(), Decimal(0))
        return {n: got.get(n, Decimal(0)) / tot for n in names} if tot else {}

    mv_row = re.compile(rf"^\d+\s+(9N\w+)\s+(HIM\d+A?)\s+(\d{{2}})/(\d{{2}})-(\d{{2}}:\d{{2}})\s+(HIM\d+A?)\s+(\d{{2}})/(\d{{2}})-(\d{{2}}:\d{{2}})\s+"
                        rf"(\d+):\s*(\d+):\s*(\d+)\s+{money}\s+{money}\s+{money}\s+{money}\s+{money}$", re.M)
    for m in mv_row.finditer(section("CUSTOMER WISE AIRCRAFT WISE MOVEMENT")):
        b = new_block(fl(m.group(2)), fl(m.group(6)), when(m.group(3), m.group(4), m.group(5)), when(m.group(7), m.group(8), m.group(9)), m.group(1))
        b["parking_time"] = f"{int(m.group(10))}:{m.group(11)[-2:]}:{m.group(12)[-2:]}"
        land, park = _d(m.group(13)), _d(m.group(14))
        if land:
            add(b, "Aircraft Landing Fee", Decimal(1), land)
        if park:
            add(b, "Aircraft Parking Fee", Decimal(1), park)
        for amt, name in ((_d(m.group(15)), "SC Fee"), (_d(m.group(16)), "FC Fee")):
            if amt:
                add(b, name, Decimal(1), amt)
    pax_row = re.compile(rf"^\d+\s+(HIM\d+A?)\s+(9N\w+)\s+(\d{{2}})/(\d{{2}})-(\d{{2}}:\d{{2}})\s+(.*?)\s+{money}\s+{money}\s+{money}$", re.M)
    for title, names in (("AIRCRAFT WISE PFC DETAILS", ["Passenger Facility Fees"]), ("AIRCRAFT WISE PSSF DETAILS", ["PSSF"]),
                         ("AIRCRAFT WISE PSC DETAILS", ["Passenger Service Charges", "PSCDCAA", "PSCDIWAN"])):
        split = shares(names) if len(names) > 1 else {names[0]: Decimal(1)}
        for m in pax_row.finditer(section(title)):
            count = Decimal(m.group(6).split()[-1])
            b = find(fl(m.group(1)), when(m.group(3), m.group(4), m.group(5)), "out", m.group(2))
            b["pax_out"] = int(count)
            amount = _d(m.group(7))
            for n, share in split.items():
                add(b, n, count, (amount * share).quantize(CENT))
    api_row = re.compile(rf"^\d+\s+(HIM\d+A?)\s+(9N\w+)\s+(\d{{2}})/(\d{{2}})-(\d{{2}}:\d{{2}})\s+(\d+)\s+{money}\s+{money}\s+{money}$", re.M)
    split = shares(["API - Payable to MOF", "API - Payable to DOF"])
    for m in api_row.finditer(section("AIRCRAFT WISE API DETAILS")):
        side = "in" if int(re.sub(r"\D", "", m.group(1))) % 2 else "out"          # H9 765 arrives, H9 766 departs
        b = find(fl(m.group(1)), when(m.group(3), m.group(4), m.group(5)), side, m.group(2))
        count, amount = Decimal(m.group(6)), _d(m.group(7))
        if side == "in":
            b["pax_in"] = int(count)
        for n, share in split.items():
            add(b, n, count, (amount * share).quantize(CENT))
    flights = []
    for b in blocks:
        b["total"] = _m(sum((_d(i["amount"]) for i in b["items"]), Decimal(0)))
        flights.append(b)
    flights.sort(key=lambda b: b["std"] or b["sta"] or "")
    # Check: the flights' lines against each tax invoice line.
    lines = defaultdict(Decimal)
    for inv in invoices:
        for n, a in inv["lines"]:
            lines[n] += a
    read = defaultdict(Decimal)
    for b in flights:
        for i in b["items"]:
            read[i["description"]] += _d(i["amount"])
    for n, a in lines.items():
        if (read.get(n, Decimal(0)) - a).copy_abs() > Decimal("0.05"):
            warnings.append(f"{n}: the detail reports add up to {_m(read.get(n, Decimal(0)))}, the tax invoice says {_m(a)}")
    total = sum(lines.values(), Decimal(0))
    p_to_day = p_to if p_to.day != p_from.day or p_to.month != p_from.month else p_to
    return {"invoice_no": "/".join(i["no"] for i in invoices)[:60], "invoice_date": inv_date.group(1) if inv_date else "",
            "period_from": p_from.isoformat(), "period_to": p_to_day.isoformat(),
            "summary": [{"description": n, "qty": "1", "rate": _m(a), "amount": _m(a)} for n, a in lines.items()],
            "grand_total": {"amount": _m(total), "vat": "0.00", "total": _m(total)}, "flights": flights,
            "invoices": [{"no": i["no"], "lines": [[n, _m(a)] for n, a in i["lines"]]} for i in invoices], "warnings": warnings}


def read_pos(data: bytes) -> dict:
    """Pos Aviation (Kuala Lumpur): the ground handling invoice (GHG) with its charge note report, a row per
    turnaround (flight in/out, date, type, STA/STD, ATA/ATD, item, SDN, quantity, rate, amount), and the cargo invoice
    (CGO) with its cargo handling weight report, a row per arriving flight (import, export, mail, total kg, rate)."""
    pages = _pdf_pages(data)
    text = "\n".join(pages)
    if "Pos Aviation" not in text and "POS AVIATION" not in text:
        raise ReadError("This is not a Pos Aviation invoice.")
    money = r"([\d,]+\.\d{2})"
    warnings: list[str] = []
    invoices = []
    for pg in pages:
        no = re.search(r"Invoice No\s*:\s*(\d+)", pg)
        if not no or "Total Amount" not in pg:
            continue
        lines = [(m.group(1).strip(), _d(m.group(2))) for m in
                 re.finditer(rf"^\d+\s+([A-Z][A-Z &/-]+?)\s+(?:\d+%\s+)?{money}$", pg, re.M)]
        ref = re.search(r"Document Reference\s*:\s*(\S+)", pg)
        remark = re.search(r"REMARKS\s*:\s*(.+)", pg)
        when = re.search(r"Document Date\s*:\s*(\S+)", pg)
        total = re.search(rf"Total Amount with Tax\s*:\s*{money}", pg)
        invoices.append({"no": no.group(1), "reference": ref.group(1) if ref else "", "remark": remark.group(1).strip() if remark else "",
                         "date": when.group(1) if when else "", "lines": lines, "total": _d(total.group(1)) if total else None})
    if not invoices:
        raise ReadError("No Pos Aviation invoice page was found.")
    period = re.search(r"Period\s*:\s*(\d{2}-\w{3}-\d{4})\s+to\s+(\d{2}-\w{3}-\d{4})", text)
    cg_period = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})\s*-\s*(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if period:
        p_from = datetime.strptime(period.group(1), "%d-%b-%Y").date()
        p_to = datetime.strptime(period.group(2), "%d-%b-%Y").date()
    elif cg_period:
        p_from = date(int(cg_period.group(3)), int(cg_period.group(2)), int(cg_period.group(1)))
        p_to = date(int(cg_period.group(6)), int(cg_period.group(5)), int(cg_period.group(4)))
    else:
        raise ReadError("The invoice period was not found.")

    blocks: list[dict] = []
    ghg_sum = Decimal(0)
    row = re.compile(rf"^\d+\s+HIMALAYA AIRLINES\s+(H9)(\d+)/(\d+)(\w?)\s+\d\s+(\d{{2}}-\w{{3}}-\d{{4}})\s+(\S+)\s+(\d{{2}}:\d{{2}})/(\d{{2}}:\d{{2}})\s+"
                     rf"(\d{{2}}:\d{{2}})/(\d{{2}}:\d{{2}})\s+(\S+)\s+\S+\s*\|\s*(.+?)\s+(\d+(?:,\s*\d+)*)\s+(\S+)\s+([\d.]+)\s+MYR\s+{money}\s+{money}$", re.M)
    for m in row.finditer(text):
        day = datetime.strptime(m.group(5), "%d-%b-%Y").date().isoformat()
        qty, rate, amount = _d(m.group(15)), _d(m.group(16)), _d(m.group(17))
        item = "Basic handling charge" if "BASIC HANDLING" in m.group(12).upper() else m.group(12).strip().title()
        b = {"flight_in": f"H9{m.group(2)}", "flight_out": f"H9{m.group(3)}", "type": m.group(6), "suffix": m.group(4),
             "sta": f"{day}T{m.group(7)}", "std": f"{day}T{m.group(8)}", "ata": f"{day}T{m.group(9)}", "atd": f"{day}T{m.group(10)}",
             "route": m.group(11), "serial": re.sub(r",\s*", ", ", m.group(13)), "pax_in": None, "pax_out": None, "key_time": True,
             "items": [{"no": "", "description": item, "qty": _q(qty), "unit": m.group(14), "rate": _m(rate), "amount": _m(amount),
                        "vat": "0.00", "remark": m.group(13)}], "total": None}
        if (qty * rate - amount).copy_abs() > Decimal("0.01"):
            warnings.append(f"{b['flight_in']}/{b['flight_out']} {day}: {qty} x {rate} is not {amount}")
        ghg_sum += amount
        blocks.append(b)
    ghg_total = re.search(rf"^TOTAL\s+{money}$", text, re.M)
    if ghg_total and _d(ghg_total.group(1)) != ghg_sum:
        warnings.append(f"The charge note rows add up to {_m(ghg_sum)}, its TOTAL is {ghg_total.group(1)}")
    cargo_sum = Decimal(0)
    cg = re.compile(r"^\d+\s+H9-0*(\d+)\s+.*?\s(\d{1,2})\s+([A-Z]{3}-[A-Z]{3})\s+([\d,.]+)\s+([\d,.]+)\s+(?:([\d,.]+)\s+)?([\d,.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d,]+\.\d{2})$", re.M)
    for m in cg.finditer(text):
        day = date(p_from.year, p_from.month, int(m.group(2))).isoformat()
        flight = f"H9{m.group(1)}"
        kg, rate, amount = _d(m.group(7)), _d(m.group(9)), _d(m.group(10))
        b = next((x for x in blocks if x["flight_in"] == flight and x["sta"][:10] == day), None)
        if b is None:
            b = {"flight_in": flight, "flight_out": "", "type": "", "sta": f"{day}T00:00", "std": None, "ata": None, "atd": None,
                 "route": m.group(3), "pax_in": None, "pax_out": None, "key_time": True, "items": [], "total": None, "cargo_only": True}
            blocks.append(b)
        b["cargo"] = {"import": _q(_d(m.group(4))), "export": _q(_d(m.group(5))), "total": _q(kg), "tonnes": m.group(8), "route": m.group(3)}
        b["items"].append({"no": "", "description": "Cargo handling weight", "qty": _q(kg), "unit": "kg", "rate": _m(rate), "amount": _m(amount),
                           "vat": "0.00", "remark": ""})
        if (kg * rate - amount).copy_abs() > Decimal("0.01"):
            warnings.append(f"Cargo {flight} {day}: {kg} kg x {rate} is not {amount}")
        cargo_sum += amount
    cg_total = re.search(rf"TOTAL AMOUNT\s+[\d,.]+\s+[\d,.]+\s+[\d,.]+\s+[\d,.]+\s+[\d.]+\s+{money}", text)
    if cg_total and _d(cg_total.group(1)) != cargo_sum:
        warnings.append(f"The cargo rows add up to {_m(cargo_sum)}, the report's total is {cg_total.group(1)}")
    for inv in invoices:
        line_sum = sum((a for _, a in inv["lines"]), Decimal(0))
        if inv["total"] is not None and line_sum != inv["total"]:
            warnings.append(f"Invoice {inv['no']}: its lines add up to {_m(line_sum)}, its total is {_m(inv['total'])}")
    if not blocks:
        raise ReadError("No flight rows were found in Pos Aviation's reports.")
    for b in blocks:
        b["total"] = _m(sum((_d(i["amount"]) for i in b["items"]), Decimal(0)))
    blocks.sort(key=lambda b: b["sta"] or "")
    total = ghg_sum + cargo_sum
    inv_total = sum((i["total"] or Decimal(0) for i in invoices), Decimal(0))
    if inv_total and inv_total != total:
        warnings.append(f"The invoices total {_m(inv_total)}, the reports {_m(total)}")
    return {"invoice_no": "/".join(i["no"] for i in invoices), "invoice_date": invoices[0]["date"], "period_from": p_from.isoformat(),
            "period_to": p_to.isoformat(), "summary": [], "flights": blocks,
            "grand_total": {"amount": _m(total), "vat": "0.00", "total": _m(total)},
            "invoices": [{"no": i["no"], "reference": i["reference"], "remark": i["remark"], "date": i["date"],
                          "lines": [[n, _m(a)] for n, a in i["lines"]], "total": _m(i["total"]) if i["total"] is not None else None}
                         for i in invoices], "warnings": warnings}


# Kuala Lumpur, Malaysia Airports (Sepang): the invoice listing (Excel). Each row is one invoice for one charge over a
# range of flight dates ("LANDING ( 02 - 06 NOV 2026 )"); the listing gives no flights, so each row is reconciled with the
# flight log's flights in its own range.
KLIA_CHARGES = {
    "LANDING": ("Landing", ["KLIA_LANDING_A319", "KLIA_LANDING_A320"]),
    "AEROBRIDGE": ("Aerobridge", ["KLIA_PBB", "KLIA_PBB_HOUR"]),
    "CIC": ("Check-in counter", ["KLIA_CIC", "KLIA_CIC_130"]),
    "PSC": ("PSC (PSC 62 + additional 5)", ["KLIA_PSC", "KLIA_PSC_ADDL", "KLIA_PSC_TRF_INTL", "KLIA_PSC_TRF_DOM"]),
    "PSSC": ("PSSC (security 6)", ["KLIA_PSSC"]),
    "FASS": ("FASS (APSS guard)", ["KLIA_FASS_GUARD", "KLIA_FASS_GUARD_75"]),
    "PARKING": ("Parking", ["KLIA_PARKING"]),
    "PBT": ("Passenger bus", ["KLIA_PBT_NB"]),
}


def _service_range(text: str, fallback_year: int) -> tuple[date, date] | None:
    """"LANDING ( 02 - 06 NOV 2026 )", "FASS (22-31 OCTOBER 2026)", "X (28 OCT - 03 NOV 2026)"."""
    m = re.search(r"\(\s*(\d{1,2})\s*(?:([A-Z]{3,9})\s*)?-\s*(\d{1,2})\s+([A-Z]{3,9})\s+(\d{4})\s*\)", text.upper())
    if not m:
        return None
    try:
        mon_to = datetime.strptime(m.group(4)[:3], "%b").month
        mon_from = datetime.strptime(m.group(2)[:3], "%b").month if m.group(2) else mon_to
    except ValueError:
        return None
    y_to = int(m.group(5))
    y_from = y_to - 1 if mon_from > mon_to else y_to
    return date(y_from, mon_from, int(m.group(1))), date(y_to, mon_to, int(m.group(3)))


def read_klia_listing(data: bytes) -> dict:
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception:
        raise ReadError("The file could not be read: save it as .xlsx and try again.") from None
    rows, warnings, title, listed_total = [], [], "", None
    for ws in wb.worksheets:
        head = None
        for r in ws.iter_rows(max_col=12, values_only=True):
            vals = list(r)
            if not head:
                for v in vals:
                    if isinstance(v, str) and "Invoice Listing" in v:
                        title = v.strip()
                if "Invoice No." in vals and "Invoice Description" in vals:
                    head = {str(v).strip(): i for i, v in enumerate(vals) if v is not None}
                continue
            desc = vals[head["Invoice Description"]] if head.get("Invoice Description") is not None else None
            amount = vals[head["Outstanding Amount"]] if "Outstanding Amount" in head else None
            if desc is None:
                if amount is not None and not vals[head.get("Invoice No.", 0)]:
                    listed_total = Decimal(str(amount)).quantize(CENT)
                continue
            desc = str(desc).strip()
            charge = next((k for k in KLIA_CHARGES if re.match(rf"{k}\b", desc.upper())), None)
            rng = _service_range(desc, 0)
            if rng is None:
                warnings.append(f"{desc}: the dates were not found; the row is listed but not reconciled")
            if charge is None:
                warnings.append(f"{desc}: not a charge the system knows; shown, not reconciled")
            rows.append({"no": vals[head["#"]] if "#" in head else len(rows) + 1, "invoice_no": str(vals[head["Invoice No."]]),
                         "document_no": str(vals[head["Document No."]]) if "Document No." in head else "",
                         "invoice_date": str(vals[head["Invoice Date"]] or ""), "due_date": str(vals[head["Invoice Due Date"]] or ""),
                         "amount": _m(Decimal(str(amount))), "description": desc, "charge": charge,
                         "from": rng[0].isoformat() if rng else None, "to": rng[1].isoformat() if rng else None})
        if rows:
            break
    wb.close()
    if not rows:
        raise ReadError("This is not Malaysia Airports' invoice listing (no Invoice No. / Invoice Description columns were found).")
    total = sum((Decimal(r["amount"]) for r in rows), Decimal(0))
    if listed_total is not None and listed_total != total:
        warnings.append(f"The rows add up to {_m(total)}, the listing's total is {_m(listed_total)}")
    ranges = [(r["from"], r["to"]) for r in rows if r["from"]]
    # Named by its first and last invoice numbers: the 1-15 and 16-end listings of a month are two uploads.
    return {"invoice_no": f"{rows[0]['invoice_no']}-{rows[-1]['invoice_no']}"[:60], "invoice_date": "",
            "period_from": min(a for a, _ in ranges), "period_to": max(b for _, b in ranges), "listing": rows, "title": title,
            "flights": [], "summary": [], "grand_total": {"amount": _m(total), "vat": "0.00", "total": _m(total)}, "warnings": warnings}


def listing_view(db: Session, station: Station, kind: str, uploads: list, date_from: date, date_to: date) -> list[dict]:
    """Each listing row against the flight log's flights in its own date range, priced at the agreement rates."""
    rows = [(u, r) for u in uploads if u.data.get("listing") for r in u.data["listing"]]
    rows = [(u, r) for u, r in rows if not r["from"] or (r["from"] <= date_to.isoformat() and r["to"] >= date_from.isoformat())]
    if not rows:
        return []
    lo = min(date.fromisoformat(r["from"]) for _, r in rows if r["from"]) if any(r["from"] for _, r in rows) else date_from
    hi = max(date.fromisoformat(r["to"]) for _, r in rows if r["to"]) if any(r["to"] for _, r in rows) else date_to
    logs = db.execute(select(FlightLog).where(FlightLog.station_id == station.id, FlightLog.operating_date >= lo,
                                              FlightLog.operating_date <= hi)).scalars().all()
    book = costing.RateBook(db, station.id, lo, hi, include_drafts=True) if logs else None
    kinds = _kinds_of(book)
    per_day: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(lambda: [Decimal(0), Decimal(0)]))
    flights_by_day: dict[str, list[str]] = defaultdict(list)
    for log in logs:
        cost = costing.cost_flight(book, log)
        day = log.operating_date.isoformat()
        flights_by_day[day].append(log.flight_number)
        for g in cost["by_contract"]:
            if kinds.get(g["contract"]) != kind:
                continue
            for ln in g["lines"]:
                per_day[day][ln["service_code"]][0] += Decimal(ln["chargeable"])
                per_day[day][ln["service_code"]][1] += Decimal(ln["amount"])
    out = []
    for u, r in rows:
        sys_qty = sys_amount = None
        flights: list[str] = []
        if r["charge"] and r["from"]:
            codes = KLIA_CHARGES[r["charge"]][1]
            sys_qty, sys_amount = Decimal(0), Decimal(0)
            d = date.fromisoformat(r["from"])
            while d <= date.fromisoformat(r["to"]):
                k = d.isoformat()
                flights += [f"{d:%d %b} {f}" for f in flights_by_day.get(k, [])]
                for c in codes:
                    q, a = per_day.get(k, {}).get(c, (Decimal(0), Decimal(0)))
                    if c != "KLIA_PSC_ADDL":          # the PSC line counts passengers once (62 + 5 on each)
                        sys_qty += q
                    sys_amount += a
                d += timedelta(days=1)
        amount = Decimal(r["amount"])
        out.append({**r, "upload": u.invoice_no, "charge_name": KLIA_CHARGES[r["charge"]][0] if r["charge"] else r["description"],
                    "system_qty": _q(sys_qty) if sys_qty is not None else None, "system_amount": _m(sys_amount) if sys_amount is not None else None,
                    "difference": _m(amount - sys_amount) if sys_amount is not None else None, "flights": flights,
                    "flag": sys_amount is None or (amount - sys_amount).copy_abs() >= CENT})
    return out


def read_qas(data: bytes) -> dict:
    """QAS's invoice: each turnaround (arrival flight with type, registration and ATA; departure flight with ATD) with
    its items, a subtotal per flight, then the summary and the total."""
    pages = _pdf_pages(data, 1)
    text = "\n".join(pages)
    if "Qatar Aviation Services" not in text and "Flight Subtotal" not in text:
        raise ReadError("This is not a QAS invoice (no flight subtotals were found).")
    inv_date = re.search(r"Date:\s*(\d{2})/(\d{2})/(\d{4})", text)
    if not inv_date:
        raise ReadError("The invoice date was not found.")
    year, inv_month = int(inv_date.group(3)), int(inv_date.group(2))
    money = r"([\d,]+\.\d{2})"
    item_re = re.compile(rf"(.+?)\s+{money}\s+{money}\s+{money}\s+((?:per|Per)\s+\S+)\s+{money}\s+{money}\s+(\d+)\s?%\s+{money}\s+{money}$")
    arr_re = re.compile(r"^(H9\s?\d+)\s+(\S+)\s+(9N\S+)\s+(\d{2})/(\d{2})\s+(\d{2}:\d{2})\s+(.*)$")
    dep_re = re.compile(r"^(H9\s?\d+)\s+(\d{2})/(\d{2})\s+(\d{2}:\d{2})\s+(.*)$")

    def when(dd: str, mm: str, hm: str) -> str:
        y = year - 1 if int(mm) > inv_month + 1 else year           # a December flight on a January invoice
        return f"{date(y, int(mm), int(dd)).isoformat()}T{hm}"

    flights, warnings, summary = [], [], []
    cur = None
    in_summary = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("SUMMARY"):
            in_summary, cur = True, None
            continue
        if in_summary:
            sm = re.match(rf"^(.+?)\s+{money}\s+((?:per|Per)\s+\S+)\s+{money}\s+{money}\s+(\d+)\s?%\s+{money}\s+{money}$", line)
            if sm:
                summary.append({"description": sm.group(1).strip(), "qty": _q(_d(sm.group(2))), "type": "", "rate": _m(_d(sm.group(4))),
                                "amount": _m(_d(sm.group(5))), "vat": _m(_d(sm.group(7))), "total": _m(_d(sm.group(8)))})
            continue
        a = arr_re.match(line)
        if a:
            cur = {"flight_in": _flight(a.group(1)), "flight_out": "", "type": "A" + a.group(2)[:2] + "0" if re.match(r"3\d[A-Z]", a.group(2)) else a.group(2),
                   "reg": a.group(3), "sta": when(a.group(4), a.group(5), a.group(6)), "ata": when(a.group(4), a.group(5), a.group(6)),
                   "items": [], "total": None}
            if cur["type"] == "A320" and a.group(2) == "319":
                cur["type"] = "A319"
            flights.append(cur)
            line = a.group(7)
        else:
            d = dep_re.match(line)
            if d and cur is not None and not cur["flight_out"]:
                cur["flight_out"] = _flight(d.group(1))
                cur["std"] = cur["atd"] = when(d.group(2), d.group(3), d.group(4))
                line = d.group(5)
        if cur is None:
            continue
        t = re.match(rf"Flight Subtotal:\s*{money}", line)
        if t:
            cur["total"] = _m(_d(t.group(1)))
            continue
        it = item_re.match(line)
        if it:
            cur["items"].append({"no": "", "description": re.sub(r"\s+", " ", it.group(1)).strip(), "qty": _q(_d(it.group(4))),
                                 "unit": it.group(5), "rate": _m(_d(it.group(6))), "amount": _m(_d(it.group(7))),
                                 "vat": _m(_d(it.group(9))), "remark": ""})
    if not flights:
        raise ReadError("No flights were found in the QAS invoice.")
    for f in flights:
        added = sum((_d(i["amount"]) for i in f["items"]), Decimal(0))
        if f["total"] is not None and added != _d(f["total"]):
            warnings.append(f"{_names(f)} {f['sta'][:10]}: the items add up to {_m(added)}, the flight subtotal is {f['total']}")
    grand = re.search(rf"Total\s?Amount \(QAR\):\s*{money}", text)
    total = sum((_d(f["total"] or "0") for f in flights), Decimal(0))
    if grand and _d(grand.group(1)) != total:
        warnings.append(f"The flights add up to {_m(total)}, the invoice total is {grand.group(1)}")
    att: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for f in flights:
        for i in f["items"]:
            att[_norm(i["description"])][0] += _d(i["qty"])
            att[_norm(i["description"])][1] += _d(i["amount"])
    for sline in summary:
        q, a = att.get(_norm(sline["description"]), [Decimal(0), Decimal(0)])
        if (q, a) != (_d(sline["qty"]), _d(sline["amount"])):
            warnings.append(f"{sline['description']}: the summary says {sline['qty']} / {sline['amount']}, the flights add up to {_q(q)} / {_m(a)}")
    doc = re.search(r"Doc\.?\s?No:\s*(\S+)", text)
    days = [f["sta"][:10] for f in flights]
    return {"invoice_no": doc.group(1) if doc else "", "invoice_date": f"{inv_date.group(1)}/{inv_date.group(2)}/{year}",
            "period_from": min(days), "period_to": max(days), "summary": summary,
            "grand_total": {"amount": grand.group(1).replace(",", ""), "vat": "0.00", "total": grand.group(1).replace(",", "")} if grand else None,
            "flights": flights, "warnings": warnings}


DXBA_LINES = [
    ("Passenger Service Charges", ["DXBA_PSC"], False),
    ("PSCDCAA", ["DXBA_PSC_DCAA"], False),
    ("PSCDIWAN", ["DXBA_PSC_DIWAN"], False),
    ("Passenger Facility Fees", ["DXBA_PFC"], False),
    ("PSSF", ["DXBA_PSSF"], False),
    ("API - Payable to MOF", ["DXBA_API_MOF"], False),
    ("API - Payable to DOF", ["DXBA_API_DOF"], False),
    ("Aircraft Landing Fee", ["DXBA_LANDING_A319", "DXBA_LANDING_A320"], False),
    ("Aircraft Parking Fee", ["DXBA_PARK_NB_FIRST", "DXBA_PARK_NB_ADDL", "DXBA_PARK_WB_FIRST3", "DXBA_PARK_WB_ADDL"], False),
    ("Aerobridge", ["DXBA_AEROBRIDGE"], False),
]
POS_LINES = [
    ("Basic handling charge", ["POS_TURN", "POS_TURN_8"], False),
    ("Cargo handling weight", ["POS_CARGO"], False),
]
MATAR_LINES = [
    ("Airport Development Fees", ["MATAR_ADF_DEP", "MATAR_ADF_TRF"], False),
    ("Passenger Facility Charges", ["MATAR_PFC_DEP", "MATAR_PFC_TRF"], False),
    ("Passenger Safety & Security Fees", ["MATAR_PSSF_DEP", "MATAR_PSSF_TRF"], False),
    ("Landing Fee", ["MATAR_LANDING_A319", "MATAR_LANDING_A320"], False),
    ("Parking Charge", ["MATAR_PARKING"], False),
    ("Aerobridge Usage Charge", ["MATAR_PLB_NB", "MATAR_PLB_WB"], False),
    ("GPU Usage Charge", ["MATAR_GPU_NB", "MATAR_GPU_WB"], False),
    ("ACU Usage Charge", ["MATAR_ACU_NB", "MATAR_ACU_WB"], False),
    ("FEGP Usage Charge", ["MATAR_FEGP_NB", "MATAR_FEGP_WB"], False),
]
QAS_LINES = [
    ("Basic handling turnaround", ["TURN_A320"], False),
    ("Aircraft cooling unit (ACU)-Single Hose (NB)", ["ACU_NB"], False),
    ("Ambulift", ["AMBULIFT"], False),
    ("Crew Bus", ["CREW_BUS"], False),
    ("Crew coordination", ["CREW_COORD"], False),
    ("D.C.S. (Handling Company)", ["DCS"], False),
    ("Ground power unit (GPU)-NB", ["GPU_28V_NB"], False),
    ("Pax Bus", ["PAX_BUS"], False),
    ("Solid waste disposal (NB)", ["WASTE_NB"], False),
    ("Toilet Service-NB", ["LAVATORY"], False),
    ("Unaccompanied minor", ["UMNR"], False),
    ("Water Service-NB", ["WATER"], False),
    ("Wheel chair (PRMs)", ["PRM_WCHR"], False),
]
QAS_NOTES = {
    "D.C.S. (Handling Company)": "QAS bills the whole month's D.C.S. passengers on one flight (the last of the invoice), so the "
                                 "flights differ one by one: compare the month's total.",
}


FORMATS: dict[tuple[str, str], dict] = {
    ("DXB", "AIRPORT"): {"agent": "Dubai Airports", "layout": "dxba", "half": 14, "reader": read_dxb_airport, "lines": DXBA_LINES, "notes": {}, "accept": ".pdf",
                         "hint": "Dubai Airports' PDF (the tax invoices for PFC, PSSF, API, landing and parking, and PSC, with their detail reports)"},
    ("KUL", "GROUND_HANDLING"): {"agent": "Pos Aviation", "layout": "pos", "reader": read_pos, "lines": POS_LINES, "notes": {}, "accept": ".pdf",
                                 "hint": "Pos Aviation's PDF (the ground handling invoice with its charge note report, and the cargo invoice with its "
                                         "cargo handling weight report)"},
    ("KUL", "AIRPORT"): {"agent": "Malaysia Airports", "layout": "klia", "reader": read_klia_listing, "lines": [], "notes": {}, "accept": ".xlsx",
                         "upload_as": "xlsx", "hint": "Malaysia Airports' invoice listing (Excel): a row per invoice, with the charge and its flight dates"},
    ("DOH", "AIRPORT"): {"agent": "MATAR", "layout": "matar", "reader": read_matar, "lines": MATAR_LINES, "notes": {}, "accept": ".pdf",
                         "hint": "MATAR's billing statement and tax invoice PDF (ADF, PFC, PSSF, landing, parking, PLB, GPU, ACU, FEGP)"},
    ("DOH", "GROUND_HANDLING"): {"agent": "QAS", "reader": read_qas, "lines": QAS_LINES, "notes": QAS_NOTES, "accept": ".pdf",
                                 "hint": "QAS's invoice PDF with its flights and summary"},
    ("DAC", "GROUND_HANDLING"): {"agent": "Biman", "layout": "biman", "reader": None, "bill_reader": read_biman_bill, "forms": True, "lines": BIMAN_LINES, "notes": BIMAN_NOTES, "template": BIMAN_TEMPLATE,
                                 "accept": ".pdf", "hint": "Biman's ground handling bill (the typed monthly bill, or the scanned handwritten forms, one page per flight)"},
    ("DMM", "AIRPORT"): {"agent": "Dammam Airports", "layout": "daco", "reader": read_daco, "lines": DACO_LINES, "notes": DACO_NOTES,
                         "accept": ".pdf", "hint": "Dammam Airports' PDF (the month's tax invoices: GPU, bridge, CUTE, passenger "
                                                   "international, check-in counters, landing and security, VDGS, baggage, with their Invoice Details)"},
    ("DMM", "GROUND_HANDLING"): {"agent": "SGS", "layout": "sgs", "reader": read_sgs, "lines": SGS_LINES, "notes": SGS_NOTES,
                                 "accept": ".pdf", "hint": "SGS's PDF (the month's tax invoices: EBT commission, basic handling and extra services)"},
    ("KTM", "GROUND_HANDLING"): {"agent": "NAC", "layout": "nac", "half": 14, "reader": read_nac, "lines": NAC_LINES, "notes": NAC_NOTES,
                                 "accept": ".pdf", "hint": "NAC's PDF (the cover letter and tax invoices HO-…; a scan is read from its text layer)"},
    ("DXB", "GROUND_HANDLING"): {"agent": "dnata", "layout": "dnata", "reader": read_dnata, "lines": DNATA_LINES, "notes": DNATA_NOTES,
                                 "accept": ".pdf", "hint": "dnata's monthly (or weekly / 15-day) tax invoice PDF with its "
                                 "flight and service attachment"},
}


# A station whose own invoice layout is not set up: its invoice is read from a table (Excel, or a PDF with a text
# table) with a row per service line, as in the template (services.standard_invoice).
STANDARD_FORMAT = {"accept": ".xlsx,.pdf", "standard": True,
                   "hint": "the invoice as an Excel file (or a PDF with a text table): a row per service line with Date, Flight, "
                           "Service, Qty, Rate and Amount. Use the template if the agent's file is not laid out that way"}


# ------------------------------------------------------------------------------------------------- the system side

def _who(db: Session, user_id) -> str:
    if user_id is None:
        return ""
    u = db.get(User, user_id)
    return u.full_name if u else ""


def _kinds_of(book) -> dict[str, str]:
    """Each contract's invoice kind. Where no contract of the station has one set, they all count as ground handling
    (the only kind the station then shows)."""
    kinds = {c.reference: c.invoice_kind for c in book.contracts.values()} if book else {}
    if kinds and not any(kinds.values()):
        kinds = {k: "GROUND_HANDLING" for k in kinds}
    return kinds


def _pair_key(log: FlightLog, blocks: dict[str, list[dict]], tz: ZoneInfo | None = None) -> str:
    """The turnaround a flight-log flight belongs to: the invoice's block on that date with this flight in or out,
    else the flight itself. Where the invoice gives times, the block whose time for this flight is nearest the flight
    log's (within 6 hours, the day before to the day after): a flight after midnight, or two on one date."""
    day = log.operating_date.isoformat()
    fl = _flight(log.flight_number)
    when = log.actual_at or log.scheduled_at
    if tz is not None and when is not None:
        t = when.astimezone(tz).replace(tzinfo=None)
        best, gap = None, timedelta(hours=6)
        for d in (log.operating_date - timedelta(days=1), log.operating_date, log.operating_date + timedelta(days=1)):
            for b in blocks.get(d.isoformat(), []):
                for side, keys in (("flight_out", ("atd", "std")), ("flight_in", ("ata", "sta"))):
                    if b.get(side) != fl:
                        continue
                    bt = next((b.get(k) for k in keys if b.get(k)), None)
                    try:
                        diff = abs(datetime.fromisoformat(bt[:16]) - t) if bt else None
                    except ValueError:
                        diff = None
                    if diff is not None and diff <= gap:
                        best, gap = b, diff
        if best is not None:
            return best["key"]
    for b in blocks.get(day, []):
        if fl in (b["flight_in"], b["flight_out"]):
            return b["key"]
    # A turnaround's two flight numbers differ by one (Doha: H9 364 in, H9 363 out): an invoice that names only one of
    # them still takes the other's flight-log entry.
    n = re.fullmatch(r"([A-Z0-9]{2})(\d+)", fl)
    if n:
        for b in blocks.get(day, []):
            for other in (b["flight_in"], b["flight_out"]):
                o = re.fullmatch(r"([A-Z0-9]{2})(\d+)", other or "")
                if o and o.group(1) == n.group(1) and abs(int(o.group(2)) - int(n.group(2))) == 1 and \
                        not any(fl in (x["flight_in"], x["flight_out"]) for x in blocks.get(day, [])):
                    return b["key"]
    return f"{day}|{fl}"


def _names(b: dict) -> str:
    return "/".join(x for x in (b.get("flight_in"), b.get("flight_out")) if x)


def _block_key(b: dict) -> str:
    when = b.get("sta") or b.get("std") or ""
    # Dubai Airports: the same flight numbers can depart twice on one date (02:32 and 23:37): the time tells them apart.
    # Pos Aviation: two turnarounds of H9 890/891 on 28 Oct, both arriving 17:15, one leaving 18:15, the other 22:30.
    times = "-".join(x for x in ((b.get("sta") or "")[11:16], (b.get("std") or "")[11:16]) if x)
    return f"{when[:10]}|{_names(b)}" + (f"|{times}" if b.get("key_time") else "")


def build(db: Session, station: Station, kind: str, date_from: date, date_to: date, user_can_drafts: bool = True) -> dict:
    fmt = FORMATS.get((station.code, kind))
    logs = db.execute(select(FlightLog).where(FlightLog.station_id == station.id, FlightLog.operating_date >= date_from,
                                              FlightLog.operating_date <= date_to)
                      .order_by(FlightLog.operating_date, FlightLog.flight_number)).scalars().all()
    uploads = db.execute(select(SummaryUpload).where(SummaryUpload.station_id == station.id, SummaryUpload.kind == kind,
                                                     SummaryUpload.period_from <= date_to, SummaryUpload.period_to >= date_from)
                         .order_by(SummaryUpload.period_from)).scalars().all()

    # The invoice's turnarounds in the dates chosen (a flight in two uploads is counted once, and flagged).
    blocks: list[dict] = []
    seen: dict[str, str] = {}
    warnings: list[str] = []
    to_confirm = 0
    for up in uploads:
        for f in up.data.get("flights", []):
            day = (f.get("sta") or f.get("std") or "")[:10]
            if f.get("status") == "PREFILLED":
                if not day or date_from.isoformat() <= day <= date_to.isoformat():
                    to_confirm += 1
                continue
            for w in form_checks(f) if f.get("status") == "ENTERED" else []:
                warnings.append(f"Form {f.get('serial') or 'page ' + str(f['page'])} ({_day(day) if day else 'no date'}): {w}")
            if not day or not (date_from.isoformat() <= day <= date_to.isoformat()):
                continue
            key = _block_key(f)
            if key in seen:
                warnings.append(f"{key.replace('|', ' ')} is in both {seen[key]} and {up.invoice_no or up.file_name}: counted once")
                continue
            seen[key] = up.invoice_no or up.file_name
            blocks.append({**f, "key": key, "day": day, "invoice_no": up.invoice_no})
    by_day: dict[str, list[dict]] = defaultdict(list)
    for b in blocks:
        by_day[b["day"]].append(b)
    try:
        tz = ZoneInfo(station.timezone)
    except Exception:
        tz = None

    # The system: each flight's charges on this invoice, at the agreement rates.
    book = costing.RateBook(db, station.id, date_from, date_to, include_drafts=True) if logs else None
    kinds = _kinds_of(book)
    code_line: dict[str, tuple[str, bool]] = {}
    if fmt:
        for name, codes, typed in fmt["lines"]:
            for c in codes:
                code_line[c] = (name, typed)
    order = {name: i for i, (name, _, _) in enumerate(fmt["lines"])} if fmt else {}
    typed_names = {name for name, _, typed in fmt["lines"] if typed} if fmt else set()

    sys_lines: dict[tuple[str, str], dict] = {}
    sys_by_pair: dict[str, dict[tuple[str, str], list[Decimal]]] = defaultdict(lambda: defaultdict(lambda: [Decimal(0), Decimal(0)]))
    pair_info: dict[str, dict] = {}
    drafts = False
    problems: list[str] = []
    # An invoice with no dates (standard layout): every flight goes to its one whole-period block.
    # Several such invoices (each for its own dates): a flight goes to the one whose dates hold it (the shortest first).
    wholes = [b for b in blocks if b.get("whole_period")] if blocks and all(b.get("whole_period") for b in blocks) else []

    def whole_for(log: FlightLog) -> str | None:
        if not wholes:
            return None
        day = log.operating_date.isoformat()
        cover = [b for b in wholes if b["day"] <= day <= (b.get("period_to") or "9999")]
        cover.sort(key=lambda b: (b.get("period_to") or "9999", b["day"]))
        return (cover or sorted(wholes, key=lambda b: b["day"]))[0]["key"]

    for log in logs:
        cost = costing.cost_flight(book, log)
        pk = whole_for(log) or _pair_key(log, by_day, tz)
        info = pair_info.setdefault(pk, {"flights": [], "types": set(), "log_ids": []})
        info["flights"].append(f"{log.flight_number} {log.route_from}-{log.route_to}")
        info["log_ids"].append(str(log.id))
        if log.aircraft_type:
            info["types"].add(log.aircraft_type)
        problems += [f"{log.flight_number} {log.operating_date:%d %b}: {p['service']}: {p['problem']}" for p in cost["problems"]]
        for g in cost["by_contract"]:
            if kinds.get(g["contract"]) != kind:
                continue
            drafts = drafts or cost.get("uses_draft_rates", False)
            for ln in g["lines"]:
                code = ln["service_code"]
                name, typed = code_line.get(code, (ln["service"], False))
                actype = (log.aircraft_type or "").upper() if typed or name in typed_names else ""
                if code.startswith("DN_TURN_A3"):
                    actype = code[-4:]
                k = (name, actype)
                qty, amount = Decimal(ln["chargeable"]), Decimal(ln["amount"])
                row = sys_lines.setdefault(k, {"qty": Decimal(0), "amount": Decimal(0), "rates": set(), "codes": set()})
                row["qty"] += qty
                row["amount"] += amount
                row["codes"].add(code)
                if qty:
                    row["rates"].add(_m(amount / qty))
                sys_by_pair[pk][k][0] += qty
                sys_by_pair[pk][k][1] += amount

    up_lines: dict[tuple[str, str], dict] = {}
    up_by_pair: dict[str, dict[tuple[str, str], list[Decimal]]] = defaultdict(lambda: defaultdict(lambda: [Decimal(0), Decimal(0)]))
    up_typed = set(typed_names)
    for up in uploads:
        up_typed |= {s["description"] for s in up.data.get("summary", []) if s.get("type")}
    remarks: dict[tuple[str, str], list[str]] = defaultdict(list)
    for b in blocks:
        for it in b["items"]:
            k = (it["description"], b["type"] if it["description"] in up_typed else "")
            row = up_lines.setdefault(k, {"qty": Decimal(0), "amount": Decimal(0), "rates": set()})
            row["qty"] += _d(it["qty"])
            row["amount"] += _d(it["amount"])
            row["rates"].add(it["rate"])
            up_by_pair[b["key"]][k][0] += _d(it["qty"])
            up_by_pair[b["key"]][k][1] += _d(it["amount"])
            if it.get("remark"):
                remarks[k].append(f"{_day(b['day'])} {_names(b)}: {it['remark']}")

    notes = {n.line_key: n for n in db.execute(select(SummaryNote).where(
        SummaryNote.station_id == station.id, SummaryNote.kind == kind, SummaryNote.date_from == date_from,
        SummaryNote.date_to == date_to)).scalars()}
    turn_rate = {t: (Decimal(next(iter(v["rates"]))) if v["rates"] else None)
                 for (n, t), v in {**up_lines, **sys_lines}.items() if n == "Turnaround handling"}

    keys = sorted(set(sys_lines) | set(up_lines), key=lambda k: (order.get(k[0], 999), k[0].lower(), k[1]))
    lines = []
    totals = {"system": Decimal(0), "uploaded": Decimal(0)}
    for k in keys:
        s, u = sys_lines.get(k), up_lines.get(k)
        sq, sa = (s["qty"], s["amount"]) if s else (Decimal(0), Decimal(0))
        uq, ua = (u["qty"], u["amount"]) if u else (Decimal(0), Decimal(0))
        totals["system"] += sa
        totals["uploaded"] += ua
        key = f"{k[0]}|{k[1]}"
        diff = bool(uploads) and (sq != uq or sa.quantize(CENT) != ua.quantize(CENT))
        reason = _reason(k, s, u, sys_by_pair, up_by_pair, pair_info, blocks, fmt, turn_rate) if diff else ""
        note = notes.get(key)
        lines.append({"key": key, "description": k[0], "type": k[1],
                      "system": {"qty": _q(sq), "rate": "/".join(sorted(s["rates"])) if s else "", "amount": _m(sa)} if s else None,
                      "uploaded": {"qty": _q(uq), "rate": "/".join(sorted(u["rates"])) if u else "", "amount": _m(ua)} if u else None,
                      "difference": {"qty": _q(uq - sq), "amount": _m(ua - sa)} if uploads else None,
                      "flag": diff, "reason": reason, "remarks": remarks.get(k, [])[:30],
                      "explanation": note.text if note else None,
                      "explained_by": None, "explained_at": note.updated_at.isoformat() if note else None})

    # By turnaround: each one with its system and invoice amounts.
    pairs = []
    for pk in sorted(set(sys_by_pair) | set(up_by_pair) | set(pair_info) | {b["key"] for b in blocks}):
        sa = sum((v[1] for v in sys_by_pair.get(pk, {}).values()), Decimal(0))
        ua = sum((v[1] for v in up_by_pair.get(pk, {}).values()), Decimal(0))
        b = next((x for x in blocks if x["key"] == pk), None)
        items = []
        for k in sorted(set(sys_by_pair.get(pk, {})) | set(up_by_pair.get(pk, {})), key=lambda k: (order.get(k[0], 999), k[0].lower(), k[1])):
            sv, uv = sys_by_pair.get(pk, {}).get(k), up_by_pair.get(pk, {}).get(k)
            items.append({"description": k[0], "type": k[1], "system_qty": _q(sv[0]) if sv else None, "system_amount": _m(sv[1]) if sv else None,
                          "uploaded_qty": _q(uv[0]) if uv else None, "uploaded_amount": _m(uv[1]) if uv else None,
                          "flag": bool(uploads) and ((sv[0] if sv else 0) != (uv[0] if uv else 0) or
                                                     (sv[1] if sv else Decimal(0)).quantize(CENT) != (uv[1] if uv else Decimal(0)).quantize(CENT))})
        info = pair_info.get(pk, {})
        pairs.append({"key": pk, "date": pk.split("|")[0], "flights": b and _names(b) or pk.split("|")[1],
                      "in_log": info.get("flights", []), "on_invoice": b is not None, "in_system": pk in pair_info,
                      "type": (b or {}).get("type") or "/".join(sorted(info.get("types", []))),
                      "sta": (b or {}).get("sta"), "ata": (b or {}).get("ata"), "std": (b or {}).get("std"), "atd": (b or {}).get("atd"),
                      "pax_in": (b or {}).get("pax_in"), "pax_out": (b or {}).get("pax_out"),
                      "reg": (b or {}).get("reg") or "", "transfer": (b or {}).get("transfer"), "transit": (b or {}).get("transit"),
                      "service": (b or {}).get("service") or "", "invoice_total": (b or {}).get("total"),
                      "flight_in": (b or {}).get("flight_in") or "", "flight_out": (b or {}).get("flight_out") or "",
                      "parking_time": (b or {}).get("parking_time") or "", "invoice_no": (b or {}).get("invoice_no") or "",
                      "route": (b or {}).get("route") or "", "suffix": (b or {}).get("suffix") or "", "cargo": (b or {}).get("cargo"),
                      "serial": (b or {}).get("serial"), "page": (b or {}).get("page"), "remark": (b or {}).get("remark") or "",
                      "system_amount": _m(sa), "uploaded_amount": _m(ua) if b else None,
                      "flag": bool(uploads) and ((b is None and sa != 0) or (b is not None and pk not in pair_info)
                                                        or (b is not None and sa.quantize(CENT) != ua.quantize(CENT))),
                      "items": items})

    covered = None
    if uploads:
        covered = {"from": min(u.period_from for u in uploads).isoformat(), "to": max(u.period_to for u in uploads).isoformat()}
    return {"station": {"id": str(station.id), "code": station.code, "name": station.name}, "kind": kind,
            "kind_label": KIND_LABEL.get(kind, kind), "agent": fmt["agent"] if fmt else None,
            "layout": fmt.get("layout") if fmt else None, "half": fmt.get("half", 15) if fmt else 15,
            "format": {"accept": fmt["accept"], "hint": fmt["hint"], "standard": False} if fmt else STANDARD_FORMAT,
            "date_from": date_from.isoformat(), "date_to": date_to.isoformat(),
            "flights_in_log": len(logs), "turnarounds_on_invoice": len(blocks), "covered": covered, "forms_to_confirm": to_confirm,
            "form_lines": [name for name, _, _ in fmt["lines"]] if fmt and fmt.get("forms") else None,
            "uploads": [{"id": str(u.id), "invoice_no": u.invoice_no, "file_name": u.file_name, "period_from": u.period_from.isoformat(),
                         "period_to": u.period_to.isoformat(), "uploaded_at": u.uploaded_at.isoformat(), "warnings": u.warnings,
                         "flights": len(u.data.get("flights", [])), "grand_total": (u.data.get("grand_total") or {}).get("total"),
                         "forms": u.data.get("forms", False), "invoice_date": u.data.get("invoice_date") or "",
                         "invoices": u.data.get("invoices") or [], "letter": u.data.get("letter"),
                         "to_confirm": sum(1 for f in u.data.get("flights", []) if f.get("status") == "PREFILLED"),
                         "remarks": u.remarks or "", "remarks_by": _who(db, u.remarks_by),
                         "remarks_at": u.remarks_at.isoformat() if u.remarks_at else None,
                         "verified": u.verified_at is not None, "verified_by": _who(db, u.verified_by),
                         "verified_at": u.verified_at.isoformat() if u.verified_at else None}
                        for u in uploads],
            "lines": lines, "pairs": pairs,
            "log_days": [{"date": log.operating_date.isoformat(), "flight": log.flight_number} for log in logs],
            "listing": listing_view(db, station, kind, uploads, date_from, date_to) if fmt and fmt.get("layout") == "klia" else [],
            "totals": {"system": _m(totals["system"]), "uploaded": _m(totals["uploaded"]) if uploads else None,
                       "difference": _m(totals["uploaded"] - totals["system"]) if uploads else None},
            "differences": sum(1 for l in lines if l["flag"]), "uses_draft_rates": drafts,
            "problems": problems[:50], "warnings": warnings[:50]}


def _day(iso: str) -> str:
    return date.fromisoformat(iso[:10]).strftime("%d %b")


def _reason(k, s, u, sys_by_pair, up_by_pair, pair_info, blocks, fmt, turn_rate) -> str:
    """Why a line differs, from the flights: missing on one side, a different count, a different rate."""
    name, actype = k
    out: list[str] = []
    if fmt and name in fmt.get("notes", {}) and u is not None:
        pct = ""
        tr = turn_rate.get(actype)
        if tr and u["rates"]:
            pct = f"{(Decimal(sorted(u['rates'])[0]) / tr * 100).quantize(Decimal('0.01')).normalize():f}%"
        out.append(fmt["notes"][name].format(pct=pct or "a share"))
    if fmt and s is None and u is not None and not any(name == n for n, _, _ in fmt["lines"]):
        out.append("This invoice line is not linked to a service of the agreement")
    if s and u and s["rates"] and u["rates"] and s["rates"] != u["rates"]:
        out.append(f"Rate: invoice {'/'.join(sorted(u['rates']))}, agreement {'/'.join(sorted(s['rates']))}")
    block_keys = {b["key"] for b in blocks}
    missing, extra, counts = [], [], []
    for pk in sorted(set(sys_by_pair) | set(up_by_pair)):
        sv = sys_by_pair.get(pk, {}).get(k)
        uv = up_by_pair.get(pk, {}).get(k)
        sq, uq = (sv[0] if sv else Decimal(0)), (uv[0] if uv else Decimal(0))
        if sq == uq:
            continue
        label = f"{_day(pk.split('|')[0])} {pk.split('|')[1]}"
        if pk not in pair_info and uq and any(b["key"] == pk and b.get("whole_period") for b in blocks):
            out.append(f"The flight log has none of this service in the invoice's dates (invoice {_q(uq)})")
        elif pk not in pair_info and uq:
            missing.append(label)
        elif pk not in block_keys and sq:
            extra.append(label)
        else:
            counts.append(f"{label}: invoice {_q(uq)}, flight log {_q(sq)}")
    if missing:
        out.append(f"Flight(s) not in the flight log: {_list(missing)}")
    if extra:
        out.append(f"Flight(s) in the flight log, not on the invoice: {_list(extra)}")
    if counts and s is None and not (fmt and name in fmt.get("notes", {})):
        out.append(f"Not entered in the flight log: {_list([c.split(':')[0] for c in counts])}")
    elif counts and u is None:
        out.append(f"Entered in the flight log, not invoiced: {_list([c.split(':')[0] for c in counts])}")
    elif counts and s is not None and u is not None:
        out.append(f"Different count: {_list(counts)}")
    return ". ".join(out)


def _list(items: list[str], n: int = 8) -> str:
    return "; ".join(items[:n]) + (f"; and {len(items) - n} more" if len(items) > n else "")


# ------------------------------------------------------------------------------------------------- Excel

def xlsx(data: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append([f"{data['station']['code']} {data['kind_label']}{' (' + data['agent'] + ')' if data['agent'] else ''}: summary "
               f"{data['date_from']} to {data['date_to']}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([f"{data['flights_in_log']} flight(s) in the flight log; {data['turnarounds_on_invoice']} turnaround(s) on the uploaded invoice(s)"])
    ws.append([])
    heads = ["Description", "A/C type", "System qty", "System rate", "System amount", "Uploaded qty", "Uploaded rate",
             "Uploaded amount", "Difference qty", "Difference amount", "Flag", "Explanation"]
    ws.append(heads)
    for c in ws[ws.max_row]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A5F")
    red = PatternFill("solid", fgColor="FDE2E1")
    num = lambda v: float(v) if v not in (None, "") else None  # noqa: E731
    for l in data["lines"]:
        s, u, d = l["system"] or {}, l["uploaded"] or {}, l["difference"] or {}
        ws.append([l["description"], l["type"], num(s.get("qty")), s.get("rate", ""), num(s.get("amount")), num(u.get("qty")),
                   u.get("rate", ""), num(u.get("amount")), num(d.get("qty")), num(d.get("amount")), "DIFFERENCE" if l["flag"] else "",
                   l["explanation"] if l["explanation"] is not None else l["reason"]])
        if l["flag"]:
            for c in ws[ws.max_row]:
                c.fill = red
        ws.cell(ws.max_row, 12).alignment = Alignment(wrap_text=True, vertical="top")
    t = data["totals"]
    ws.append(["Total", "", None, "", num(t["system"]), None, "", num(t["uploaded"]), None, num(t["difference"])])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    for col, w in zip("ABCDEFGHIJKL", (48, 9, 11, 12, 14, 12, 12, 15, 13, 16, 12, 80)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=5):
        for c in row[2:10]:
            c.number_format = "#,##0.00"
    fl = wb.create_sheet("By turnaround")
    fl.append(["Date", "Flights", "Type", "In flight log", "On invoice", "System amount", "Uploaded amount", "Flag"])
    for p in data["pairs"]:
        fl.append([p["date"], p["flights"], p["type"], ", ".join(p["in_log"]) or "no", "yes" if p["on_invoice"] else "no",
                   num(p["system_amount"]), num(p["uploaded_amount"]), "DIFFERENCE" if p["flag"] else ""])
    for col, w in zip("ABCDEFGH", (12, 14, 8, 40, 10, 15, 15, 12)):
        fl.column_dimensions[col].width = w
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
