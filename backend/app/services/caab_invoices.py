"""Dhaka: the CAAB tax documents of a month, read into invoice lines for the reconciliation.

Three kinds arrive, each its own document:
- P7P8: CAAB's "Bill for Airport Development Fee & Security Fee" (a text PDF). Page 1 has the rates (SAARC / outside
  SAARC), the amounts and the 15% VAT; page 2 a row per flight: passengers, infants, transits, others and fee-paying
  passengers, SAARC and outside SAARC, and the amount. Infants pay these fees (they are among the fee-paying).
- OW and FATT: the monthly "Calculation of Excise Duty Tax (OW tax)" and "... Foreign Air Travel Tax (FATT)" sheets,
  scanned. A row per day: date, flight, total pax, ... and the payable pax by area: Ar-1 (outside SAARC), Ar-2 (SAARC),
  Ar-3 (rest of the world), Total Pax; a TOTAL row; below, "262 x 2500 = 655,000" per area.
  The scan is read with text recognition, cell by cell: the grid lines are found and taken out, each column read, and
  every row checked (Ar-1 + Ar-2 + Ar-3 = Total Pax = Total No of Pax). A row that does not add up is read again cell by
  cell; one that still does not is flagged for the user to check, never guessed silently. The column totals are checked
  against the TOTAL row and the area lines.
Each document keeps its lines as read ("details") so they can be corrected on the page; the invoice lines are built
from them.
"""
from __future__ import annotations

import csv
import io
import itertools
import re
import subprocess
from datetime import date, datetime
from decimal import Decimal
from typing import Any

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
FULL_MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"]
# The sheets' areas: Ar-1 outside SAARC, Ar-2 SAARC, Ar-3 the rest of the world.
AREA_CODES = {"OW": ("CAAB_OW_ASIA", "CAAB_OW", "CAAB_OW_WORLD"), "FATT": ("CAAB_FATT_AREA2", "CAAB_FATT", "CAAB_FATT_AREA1")}
AREA_NAMES = ("Ar-1, outside SAARC", "Ar-2, SAARC", "Ar-3")
KIND_LABEL = {"P7P8": "Airport development & security fee bill (P7/P8)", "OW": "OW tax (excise duty) sheet",
              "FATT": "FATT (foreign air travel tax) sheet", "OTHER": "CAAB invoice"}


class ReadError(ValueError):
    def __init__(self, message: str, month: date | None = None):
        super().__init__(message)
        self.month = month


def _money(d: Decimal) -> str:
    return f"{d.quantize(Decimal('0.01')):f}"


def _num(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


def _flight(s: str) -> str:
    return re.sub(r"[\s-]", "", s).upper()


# ------------------------------------------------------------------------------------------------- which document

def pdf_text(data: bytes) -> str:
    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n".join((p.extract_text(layout=True) or "") for p in pdf.pages)
    except Exception:
        raise ReadError("The PDF could not be read.") from None


def read(data: bytes, filename: str = "") -> dict | None:
    """The document read: {kind, month, invoice_no, details, warnings}; None when it is not one of these (an Excel
    invoice or another layout: read by the generic invoice reader)."""
    if not data.startswith(b"%PDF-"):
        return None
    text = pdf_text(data)
    if "AIRPORT DEVELOPMENT FEE" in text.upper() and "SECURITY FEE" in text.upper():
        return read_p7p8(text)
    chars = len(re.sub(r"\W", "", text))
    if chars < 300:                                  # (almost) no text layer: a scan
        try:
            return read_sheet(data)
        except ReadError:
            if chars < 20:
                raise
            return None                              # a short text PDF: the generic reader's
    return None
    return None


# ------------------------------------------------------------------------------------------------- P7 / P8 bill

def read_p7p8(text: str) -> dict:
    t = text.replace(" ", " ")
    warnings: list[str] = []
    bill = re.search(r"Bill No:\s*(\S+)", t)
    period = re.search(r"From:\s*(\d{1,2}-\w{3}-\d{4})\s+To:\s*(\d{1,2}-\w{3}-\d{4})", t)
    if not period:
        raise ReadError("The bill's period (From ... To ...) was not found.")
    start = datetime.strptime(period.group(1), "%d-%b-%Y").date()
    rates = {}
    for key, label in (("P7", r"Airport Development Fee"), ("P8", r"Passenger Security Fee")):
        m = re.search(label + r"[^\n]*?([\d.]+)\s*US\$\s+([\d.]+)\s*US\$\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})", t, re.I)
        if not m:
            raise ReadError(f"The {label.lower()} line (rates, amount, VAT) was not found on page 1.")
        rates[key] = {"saarc": _num(m.group(1)), "outside": _num(m.group(2)), "amount": _num(m.group(3)), "vat": _num(m.group(4))}
    flights = []
    for m in re.finditer(r"^\s*\d+\s+(H9-?\s?\d+)\s+(\d{1,2}-\w{3}-\d{4})\s+((?:\d+\s+){10})([\d,]+\.\d{2})\s*$", t, re.M):
        n = [int(x) for x in m.group(3).split()]
        flights.append({"date": datetime.strptime(m.group(2), "%d-%b-%Y").date().isoformat(), "flight": _flight(m.group(1)),
                        "pax_saarc": n[0], "pax_outside": n[1], "infant_saarc": n[2], "infant_outside": n[3],
                        "transit_saarc": n[4], "transit_outside": n[5], "others_saarc": n[6], "others_outside": n[7],
                        "fee_saarc": n[8], "fee_outside": n[9], "amount": _money(_num(m.group(4)))})
    if not flights:
        raise ReadError("No flight rows (Flight No, Departure date ...) were found on the bill's flight page.")
    details = {"rates": {k: {f: _money(v) for f, v in r.items()} for k, r in rates.items()}, "flights": flights}
    return {"kind": "P7P8", "month": date(start.year, start.month, 1), "invoice_no": bill.group(1) if bill else "",
            "details": details, "warnings": warnings + check_p7p8(details)}


def check_p7p8(details: dict) -> list[str]:
    """Each flight's amount, and the bill's totals, against the passengers and rates."""
    r = {k: {f: Decimal(v) for f, v in x.items()} for k, x in details["rates"].items()}
    out = []
    tot = {"P7": Decimal(0), "P8": Decimal(0)}
    for f in details["flights"]:
        p7 = f["fee_saarc"] * r["P7"]["saarc"] + f["fee_outside"] * r["P7"]["outside"]
        p8 = f["fee_saarc"] * r["P8"]["saarc"] + f["fee_outside"] * r["P8"]["outside"]
        tot["P7"] += p7
        tot["P8"] += p8
        if p7 + p8 != Decimal(f["amount"]):
            out.append(f"{f['date']} {f['flight']}: {f['fee_saarc']} SAARC and {f['fee_outside']} outside SAARC fee-paying passengers "
                       f"come to USD {_money(p7 + p8)}, but the bill says {f['amount']}")
    for k, name in (("P7", "airport development fee"), ("P8", "security fee")):
        if tot[k] != r[k]["amount"]:
            out.append(f"The flights' {name} comes to USD {_money(tot[k])}, but the bill's total is {_money(r[k]['amount'])}")
    return out


def lines_p7p8(details: dict) -> list[dict]:
    r = {k: {f: Decimal(v) for f, v in x.items()} for k, x in details["rates"].items()}
    rows = []
    for f in details["flights"]:
        for code, key, side in (("CAAB_P7", "P7", "saarc"), ("CAAB_P7_NS", "P7", "outside"), ("CAAB_P8", "P8", "saarc"), ("CAAB_P8_NS", "P8", "outside")):
            pax = f[f"fee_{side}"]
            rows.append({"code": code, "text": f"{key} {'SAARC' if side == 'saarc' else 'outside SAARC'}", "date": f["date"], "flight": f["flight"],
                         "pax": pax, "rate": f"{r[key][side].normalize():f}", "amount": _money(pax * r[key][side]), "currency": "USD"})
    fee = sum(f["fee_saarc"] + f["fee_outside"] for f in details["flights"])
    for code, key in (("CAAB_E5_P7", "P7"), ("CAAB_E5_P8", "P8")):
        rows.append({"code": code, "text": f"15% VAT on {key}", "pax": fee, "rate": None, "amount": _money(r[key]["vat"]), "currency": "USD"})
    return rows


# ------------------------------------------------------------------------------------------------- the scanned sheets

def _tesseract(img, psm: int, digits: bool) -> list[tuple[float, float, str]]:
    import cv2
    cfg = ["--psm", str(psm)] + (["-c", "tessedit_char_whitelist=0123456789"] if digits else [])
    p = subprocess.run(["tesseract", "stdin", "stdout", *cfg, "tsv"], input=cv2.imencode(".png", img)[1].tobytes(),
                       capture_output=True, timeout=60)
    rows = csv.DictReader(io.StringIO(p.stdout.decode(errors="ignore")), delimiter="\t", quoting=csv.QUOTE_NONE)
    return [(int(r["left"]) + int(r["width"]) / 2, int(r["top"]) + int(r["height"]) / 2, r["text"])
            for r in rows if (r.get("text") or "").strip()]


def _lines(mask, axis: int) -> list[int]:
    import numpy as np
    prof = mask.sum(axis=axis) / 255
    idx = np.where(prof > prof.max() * 0.35)[0]
    groups: list[list[int]] = []
    for i in idx:
        if groups and i - groups[-1][-1] <= 3:
            groups[-1].append(int(i))
        else:
            groups.append([int(i)])
    return [int(sum(g) / len(g)) for g in groups]


def _page(data: bytes):
    """The scan as a grey image, the right way up (the sheets are scanned sideways)."""
    import numpy as np
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(data)
    base = pdf[0].render(scale=300 / 72).to_pil().convert("L")
    best, score = None, -1
    for rot in (-90, 90, 0, 180):
        img = base.rotate(rot, expand=True)
        small = np.array(img.resize((img.width // 2, img.height // 2)))
        words = " ".join(t for _, _, t in _tesseract(small, 3, False)).upper()
        s = sum(words.count(w) for w in ("TOTAL", "PAX", "DATE", "FLIGHT", "CALCULATION", "MONTH", "OCT", "H9"))
        if s > score:
            best, score = img, s
        if s >= 12:
            break
    return np.array(best)


def read_sheet(data: bytes) -> dict:
    import cv2
    import numpy as np
    a = _page(data)
    bw = cv2.adaptiveThreshold(a, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    hm = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (a.shape[1] // 25, 1)))
    vm = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, a.shape[0] // 30)))
    ys, xs = _lines(hm, 1), _lines(vm, 0)
    if len(ys) < 5 or len(xs) < 8:
        raise ReadError("This scanned image has no table that could be read. Import a clearer scan of CAAB's OW or FATT sheet, or the Excel file.")
    grid = cv2.dilate(cv2.bitwise_or(hm, vm), cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
    clean = a.copy()
    clean[grid > 0] = 255

    def prep(img, scale=2):
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        return cv2.copyMakeBorder(img, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)

    # The title (kind and month) and the lines under the table (rates per area).
    head_text = " ".join(t for _, _, t in _tesseract(prep(clean[max(0, ys[0] - 400):ys[0], :], 1), 6, False)).upper()
    foot_text = " ".join(t for _, _, t in _tesseract(prep(clean[ys[-1]:min(a.shape[0], ys[-1] + 500), :], 1), 6, False))
    kind = "OW" if re.search(r"EXCISE|OW\s*TAX", head_text) else "FATT" if re.search(r"FATT|FOREIGN\s*AIR", head_text) else None
    if kind is None:
        raise ReadError("This scan is not an OW tax or FATT calculation sheet (its title was not recognised).")
    mm = re.search(r"(" + "|".join(FULL_MONTHS) + r")\W*(20\d\d)", head_text)

    # Column headings: the text above each column.
    header_top = max(0, ys[0] - 330)
    heads = []
    for ci in range(len(xs) - 1):
        crop = clean[header_top:ys[1], xs[ci] + 3:xs[ci + 1] - 3]
        heads.append(re.sub(r"\s+", " ", " ".join(t for _, _, t in _tesseract(prep(crop), 6, False))).upper())

    def col(pattern: str, last: bool = True) -> int | None:
        found = [i for i, h in enumerate(heads) if re.search(pattern, h)]
        return (found[-1] if last else found[0]) if found else None
    cols = {"date": col(r"\bDATE\b", False), "flight": col(r"FLIGHT", False), "total": col(r"TOTAL\s*NO", False),
            "transit": col(r"TRNST|TRANSIT", False), "chd": col(r"CHD\s*0"), "ar1": col(r"\bAR\W?1\b"), "ar2": col(r"\bAR\W?2\b"),
            "ar3": col(r"\bAR\W?3\b"), "pax": col(r"TOTAL\s*PAX")}
    missing = [k for k in ("date", "total", "ar1", "ar2", "pax") if cols[k] is None]
    if missing:
        raise ReadError(f"The sheet's columns could not all be found (missing: {', '.join(missing)}). Import a clearer scan.")

    rows_y = list(zip(ys[1:-1], ys[2:]))
    top, bottom = ys[1], ys[-1]

    def read_column(ci: int, digits: bool = True) -> list[str]:
        crop = clean[top:bottom, xs[ci] + 6:xs[ci + 1] - 6]
        out = [""] * len(rows_y)
        for _, yc, text in _tesseract(prep(crop), 6, digits):
            y = (yc - 20) / 2 + top
            for i, (r0, r1) in enumerate(rows_y):
                if r0 <= y < r1:
                    out[i] = (out[i] + " " + text).strip()
        return out

    def read_cell(i: int, ci: int) -> set[int]:
        r0, r1 = rows_y[i]
        cell = clean[r0 + 3:r1 - 2, xs[ci] + 6:xs[ci + 1] - 6]
        got = set()
        for scale in (2, 3):
            for img in (cell, cv2.threshold(cell, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]):
                txt = "".join(t for _, _, t in _tesseract(prep(img, scale), 7, True))
                if txt.isdigit():
                    got.add(int(txt))
        if (cell < 128).sum() < 15:          # nothing written: blank
            got.add(0)
        return got

    raw = {k: read_column(c, k == "date") if c is not None else [""] * len(rows_y) for k, c in cols.items() if k != "flight"}
    flights = read_column(cols["flight"], False) if cols["flight"] is not None else [""] * len(rows_y)
    sl = read_column(0, False)
    month_guess = None
    if mm:
        month_guess = date(int(mm.group(2)), FULL_MONTHS.index(mm.group(1)) + 1, 1)

    def as_int(s: str) -> int | None:
        s = re.sub(r"\D", "", s or "")
        return int(s) if s else None

    lines, warnings = [], []
    total_row = None
    for i in range(len(rows_y)):
        label = (raw["date"][i] + " " + sl[i]).upper()
        vals = {k: as_int(raw[k][i]) for k in ("total", "transit", "chd", "ar1", "ar2", "ar3", "pax")}
        if "TOTAL" in label:
            total_row = vals
            continue
        dm = re.search(r"(\d{1,2})\D{0,3}(" + "|".join(m.title() for m in MONTHS) + r"|" + "|".join(MONTHS) + r")", raw["date"][i], re.I)
        day = int(dm.group(1)) if dm and 1 <= int(dm.group(1)) <= 31 else i + 1      # the sheet's rows are the days in order
        for k in ("ar3", "transit", "chd"):
            if vals[k] is None:
                vals[k] = 0
        check = ""
        ok = lambda v: None not in (v["ar1"], v["ar2"], v["ar3"], v["pax"], v["total"]) and \
            v["ar1"] + v["ar2"] + v["ar3"] == v["pax"] == v["total"]
        if not ok(vals):
            cand = {k: {vals[k]} - {None} | read_cell(i, cols[k]) for k in ("total", "ar1", "ar2", "ar3", "pax") if cols[k] is not None}
            fits = [dict(zip(cand, combo)) for combo in itertools.product(*cand.values())
                    if len(cand) == 5 and combo[1] + combo[2] + combo[3] == combo[4] == combo[0]]
            if fits:
                best = max(fits, key=lambda f: sum(f[k] == vals[k] for k in f))
                vals.update(best)
                check = "read again cell by cell"
            else:
                check = "could not be read with certainty: check"
        if not ok(vals):
            check = "could not be read with certainty: check"
        lines.append({"day": day, "flight": _flight(flights[i]) if re.search(r"\d", flights[i]) else "H9679",
                      "total": vals["total"] or 0, "transit": vals["transit"], "chd": vals["chd"],
                      "ar1": vals["ar1"] or 0, "ar2": vals["ar2"] or 0, "ar3": vals["ar3"] or 0, "pax": vals["pax"] or 0,
                      "check": check if check.endswith("check") else ""})
    # A TOTAL row not recognised by its label: the row after the last day whose figures are the days' sums.
    if total_row is None and lines and lines[-1]["day"] > 31 or (total_row is None and len(lines) > 1 and
                                                                  lines[-1]["pax"] == sum(r["pax"] for r in lines[:-1]) > 0):
        last = lines.pop()
        total_row = {k: last[k] for k in ("total", "transit", "chd", "ar1", "ar2", "ar3", "pax")}
    # The area lines under the table: "262 x 2500 = 655,000", in area order.
    rates = [int(m.group(2).replace(",", "")) for m in re.finditer(r"(\d[\d,]*)\s*[xX×]\s*(\d[\d,]*)\s*=\s*([\d,]+)", foot_text)]
    details = {"day_rows": lines, "total_row": total_row or {}, "rates": rates[:3], "title_month": month_guess.isoformat() if month_guess else None}
    warnings += check_sheet(kind, details)
    return {"kind": kind, "month": month_guess, "invoice_no": "", "details": details, "warnings": warnings}


DEFAULT_RATES = {"OW": [2500, 1000, 4000], "FATT": [4000, 2000, 6000]}


def check_sheet(kind: str, details: dict) -> list[str]:
    out = []
    rows = details["day_rows"]
    for r in rows:
        if r["ar1"] + r["ar2"] + r["ar3"] != r["pax"] or r["pax"] != r["total"]:
            out.append(f"Day {r['day']}: Ar-1 {r['ar1']} + Ar-2 {r['ar2']} + Ar-3 {r['ar3']} = {r['ar1'] + r['ar2'] + r['ar3']}, "
                       f"Total Pax {r['pax']}, Total No of Pax {r['total']}: check")
    tr = details.get("total_row") or {}
    for k, name in (("ar1", "Ar-1"), ("ar2", "Ar-2"), ("ar3", "Ar-3"), ("pax", "Total Pax")):
        s = sum(r[k] for r in rows)
        if tr.get(k) is not None and tr[k] != s:
            out.append(f"{name}: the days add up to {s}, the sheet's TOTAL row says {tr[k]}: check the days")
    if len(details.get("rates") or []) < 2:
        out.append(f"The rates under the table could not be read: the agreement's {'/'.join(map(str, DEFAULT_RATES[kind]))} are used")
    return out


def lines_sheet(kind: str, details: dict, month: date) -> list[dict]:
    rates = (details.get("rates") or []) + DEFAULT_RATES[kind][len(details.get("rates") or []):]
    rows = []
    for r in details["day_rows"]:
        if not r["total"] and not r["pax"]:
            continue                                        # no flight that day
        try:
            d = date(month.year, month.month, r["day"]).isoformat()
        except ValueError:
            continue
        for n, (k, code) in enumerate(zip(("ar1", "ar2", "ar3"), AREA_CODES[kind])):
            if r[k] or n < 2:
                rows.append({"code": code, "text": f"{kind} {AREA_NAMES[n]}", "date": d, "flight": r["flight"], "pax": r[k],
                             "rate": str(rates[n]), "amount": _money(Decimal(r[k] * rates[n])), "currency": "BDT",
                             **({"check": r["check"]} if r.get("check") else {})})
    return rows


def lines_for(kind: str, details: dict, month: date) -> list[dict]:
    return lines_p7p8(details) if kind == "P7P8" else lines_sheet(kind, details, month)


def recheck(kind: str, details: dict) -> list[str]:
    return check_p7p8(details) if kind == "P7P8" else check_sheet(kind, details)
