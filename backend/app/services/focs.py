"""FOCS: the Flight Dispatch day-to-day record and shift handover (Flight Dispatch Process Manual, Appendix 29).

The station's own workbook (focs_template.xlsx, Sheet1) is the format. A day is held as the values a dispatcher
types into it; everything the workbook works out with formulas is worked out here (and the same way on the page),
and a download writes the day's values back into the workbook's own input cells, so the layout, colours, lists,
conditional formatting and every formula stay exactly as in the original.

Input cells of the workbook:
- C8 the date; P2/T2 night handover by / day takeover by, P5/T5 day handover by / night takeover by; V2 revision,
  V5 effective date.
- Rows 10-13: aircraft (A), MEL NIL/YES (B) and its note (C), CDL NIL/YES (D) and its note (E), and F.
- Rows 16-21: the check before shift take-over (B) and NIL/YES (F).
- Rows 10-24: METAR station (G) and the stations to check (I).
- Rows 9-22: the IOCC emergency contact list: S.N. (P), title (Q), name (S), contact 1 (U), contact 2 (W), tick (Y);
  Q23 its note.
- Rows 29-44 (16 flights, "don't delete row 29 to 44"): date A, flight B, sector C-D, STD E, STA F, rescheduled
  time G, aircraft H, door close I, out J, off K, on L, in M, pax Q, cargo R, EET S, RNP V, VOR W, delay details Z
  (XXD for a cancelled flight), delay codes AA (comma separated), remarks CX.
- B46-B48 the notes, C49 the CMP call-out message template, H60 abnormal flights.

Formulas of the workbook, rows 29-44 (r):
- N air time = MOD(ON - OFF, 1); O block time = MOD(IN - OUT, 1)
- P seats offered = 144 for 9N-AJK, 180 for 9N-ALM, 9N-ALV, 9N-ALW, else "NA"
- T ETA = EET + OFF; U trend METAR check = ETA - 1 hour
- X total delay = OUT - STD, taken across midnight when the difference is more than 12 hours
- Y = 0 when Z is "XXD", blank when X <= 15 minutes, else 1
- AB-CW: each IATA delay code (11 ... 99) listed in AA; row 45 counts each code
Row 45: C count of sectors, N/O/P/Q sums, Y count of 1s. Operational data H57-H69: scheduled = C45, cancelled =
COUNTIF(Z, "XXD"), operated = scheduled - cancelled, delayed = Y45, normal = operated - delayed, abnormal typed,
on-time performance = normal / operated, load factor = pax / seats, total utilisation = block total, per aircraft
= total / 4, A319 = block of 9N-AJK, A320 = block of 9N-ALM, 9N-ALV and 9N-ALW.
"""
from __future__ import annotations

import copy
import io
import re
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell

TEMPLATE = Path(__file__).resolve().parent.parent / "focs_template.xlsx"

FIRST_ROW, LAST_ROW = 29, 44
FLIGHT_ROWS = LAST_ROW - FIRST_ROW + 1
HEADER = {"night_handover_by": "P2", "day_takeover_by": "T2", "day_handover_by": "P5", "night_takeover_by": "T5",
          "rev": "V2", "wef": "V5"}
AIRCRAFT_ROWS = range(10, 14)
AIRCRAFT_COLS = {"reg": "A", "mel": "B", "mel_note": "C", "cdl": "D", "cdl_note": "E", "note": "F"}
CHECK_ROWS = range(16, 22)
METAR_ROWS = range(10, 25)
CONTACT_ROWS = range(9, 23)
CONTACT_COLS = {"sn": "P", "title": "Q", "name": "S", "contact1": "U", "contact2": "W"}
NOTE_CELLS = ("B46", "B47", "B48")
TEXT_COLS = {"date": "A", "flight_no": "B", "from": "C", "to": "D", "reg": "H", "delay_details": "Z", "delay_codes": "AA",
             "remarks": "CX"}
TIME_COLS = {"std": "E", "sta": "F", "resched": "G", "door_close": "I", "out": "J", "off": "K", "on": "L", "in": "M", "eet": "S"}
NUM_COLS = {"pax": "Q", "cargo": "R"}
TICK_COLS = {"rnp": "V", "vor": "W"}
TICK = "ü"  # the workbook's tick: "ü" in Wingdings

SEATS = {"9N-AJK": 144, "9N-ALM": 180, "9N-ALV": 180, "9N-ALW": 180}
A319 = ("9N-AJK",)
A320 = ("9N-ALM", "9N-ALV", "9N-ALW")
FLEET_FOR_UTILISATION = 4
DELAY_CODES = (11, 12, 13, 14, 15, 16, 17, 18, 19, 21, 22, 23, 24, 25, 26, 27, 28, 29, 31, 32, 33, 34, 35, 36, 37, 38, 39,
               41, 42, 43, 44, 45, 46, 47, 48, 51, 52, 55, 56, 57, 58, 61, 62, 63, 64, 65, 66, 67, 68, 69, 71, 72, 73, 75,
               76, 77, 81, 82, 83, 84, 85, 86, 87, 88, 89, 91, 92, 93, 94, 95, 96, 97, 98, 99)


class NotFocsFormat(ValueError):
    pass


# ---- values in and out of cells ------------------------------------------------------------------------------------

def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def hhmm(v: Any) -> str:
    """A time typed into the workbook, as HH:MM: a time, a date-time, a fraction of a day, a number typed as HHMM
    (the workbook's delay formula accepts both), or text such as 1:25 or 0125."""
    if v is None or v == "":
        return ""
    if isinstance(v, datetime):
        v = v.time()
    if isinstance(v, time):
        return f"{v.hour:02d}:{v.minute:02d}"
    if isinstance(v, (int, float)):
        if v > 1:  # typed as HHMM
            n = int(round(v))
            return f"{(n // 100) % 24:02d}:{n % 100:02d}" if n % 100 < 60 else ""
        m = int(round(float(v) * 1440)) % 1440
        return f"{m // 60:02d}:{m % 60:02d}"
    s = str(v).strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", s) or re.fullmatch(r"(\d{1,2})(\d{2})", s)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    return ""


def minutes(t: str) -> int:
    """HH:MM as minutes; a blank time counts as 0, as a blank cell does in the workbook."""
    if not t:
        return 0
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _number(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        n = float(str(v).replace(",", ""))
    except ValueError:
        return None
    return int(n) if n.is_integer() else n


def _day(v: Any) -> str:
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = _text(v)
    for fmt in ("%Y-%m-%d", "%d-%b-%y", "%d-%b-%Y", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return ""


# ---- reading the workbook ------------------------------------------------------------------------------------------

def blank_flight() -> dict:
    return {**{k: "" for k in (*TEXT_COLS, *TIME_COLS)}, "pax": None, "cargo": None, "rnp": False, "vor": False}


def _sheet(data: bytes | Path):
    wb = load_workbook(io.BytesIO(data) if isinstance(data, bytes) else data)
    ws = wb.worksheets[0]
    a6, a27, b27 = _text(ws["A6"].value).upper(), _text(ws["A27"].value).upper(), _text(ws["B27"].value).upper()
    if "DAY TO DAY RECORD" not in a6 or a27 != "DATE" or not b27.startswith("FLT"):
        raise NotFocsFormat("This workbook is not in the FOCS format (Flight Dispatch day to day record and shift handover).")
    return wb, ws


def read_sheet(ws) -> tuple[str, dict]:
    """The day (C8) and the record held in a sheet of the FOCS format."""
    v = lambda ref: ws[ref].value  # noqa: E731
    flights = []
    for r in range(FIRST_ROW, LAST_ROW + 1):
        f = blank_flight()
        for k, col in TEXT_COLS.items():
            f[k] = _day(v(f"{col}{r}")) if k == "date" else _text(v(f"{col}{r}"))
        for k, col in TIME_COLS.items():
            f[k] = hhmm(v(f"{col}{r}"))
        for k, col in NUM_COLS.items():
            f[k] = _number(v(f"{col}{r}"))
        for k, col in TICK_COLS.items():
            f[k] = bool(_text(v(f"{col}{r}")))
        flights.append(f)
    record = {
        "header": {k: _text(v(ref)) for k, ref in HEADER.items()},
        "aircraft": [{k: _text(v(f"{col}{r}")) for k, col in AIRCRAFT_COLS.items()} for r in AIRCRAFT_ROWS],
        "checks": [{"label": _text(v(f"B{r}")), "value": _text(v(f"F{r}"))} for r in CHECK_ROWS],
        "metar": [{"station": _text(v(f"G{r}")), "check": _text(v(f"I{r}"))} for r in METAR_ROWS],
        "contacts": [{**{k: _text(v(f"{col}{r}")) for k, col in CONTACT_COLS.items()}, "tick": bool(_text(v(f"Y{r}")))}
                     for r in CONTACT_ROWS],
        "contact_note": _text(v("Q23")),
        "flights": flights,
        "notes": [_text(v(ref)) for ref in NOTE_CELLS],
        "cmp_template": _text(v("C49")),
        "abnormal_flights": int(_number(v("H60")) or 0),
    }
    return _day(v("C8")), record


def parse(data: bytes) -> tuple[str, dict]:
    _, ws = _sheet(data)
    return read_sheet(ws)


_DEFAULT: dict | None = None


def default_record() -> dict:
    """The reference parts of the station's workbook (handover names, aircraft, checks, METAR stations, contacts,
    notes) with no flights: the start of a first day."""
    global _DEFAULT
    if _DEFAULT is None:
        _, ws = _sheet(TEMPLATE)
        _, rec = read_sheet(ws)
        rec["flights"] = [blank_flight() for _ in range(FLIGHT_ROWS)]
        rec["abnormal_flights"] = 0
        _DEFAULT = rec
    return copy.deepcopy(_DEFAULT)


def next_day_from(previous: dict) -> dict:
    """A new day starts from the last day's handover: the same reference parts, aircraft status and checks, but no
    flights."""
    rec = copy.deepcopy(previous)
    rec["flights"] = [blank_flight() for _ in range(FLIGHT_ROWS)]
    rec["abnormal_flights"] = 0
    return rec


# ---- writing the workbook ------------------------------------------------------------------------------------------

def _put(ws, ref: str, value: Any) -> None:
    cell = ws[ref]
    if isinstance(cell, MergedCell):  # only the top-left cell of a merged range holds a value
        return
    cell.value = value


def _time_value(t: str) -> time | None:
    if not t:
        return None
    h, m = t.split(":")
    return time(int(h), int(m))


def build(day: date, record: dict) -> bytes:
    wb, ws = _sheet(TEMPLATE)
    _put(ws, "C8", datetime(day.year, day.month, day.day))
    for k, ref in HEADER.items():
        _put(ws, ref, record["header"].get(k) or None)
    for r, a in zip(AIRCRAFT_ROWS, record["aircraft"]):
        for k, col in AIRCRAFT_COLS.items():
            _put(ws, f"{col}{r}", a.get(k) or None)
    for r, c in zip(CHECK_ROWS, record["checks"]):
        _put(ws, f"B{r}", c.get("label") or None)
        _put(ws, f"F{r}", c.get("value") or None)
    for r, m in zip(METAR_ROWS, record["metar"]):
        _put(ws, f"G{r}", m.get("station") or None)
        _put(ws, f"I{r}", m.get("check") or None)
    for r, c in zip(CONTACT_ROWS, record["contacts"]):
        for k, col in CONTACT_COLS.items():
            val = c.get(k) or None
            _put(ws, f"{col}{r}", int(val) if k == "sn" and val and val.isdigit() else val)
        _put(ws, f"Y{r}", TICK if c.get("tick") else None)
    _put(ws, "Q23", record.get("contact_note") or None)
    flights = list(record["flights"]) + [blank_flight()] * FLIGHT_ROWS
    for r, f in zip(range(FIRST_ROW, LAST_ROW + 1), flights):
        for k, col in TEXT_COLS.items():
            val = f.get(k) or None
            if k == "date" and val:
                d = date.fromisoformat(val)
                val = datetime(d.year, d.month, d.day)
            _put(ws, f"{col}{r}", val)
        for k, col in TIME_COLS.items():
            _put(ws, f"{col}{r}", _time_value(f.get(k) or ""))
        for k, col in NUM_COLS.items():
            _put(ws, f"{col}{r}", f.get(k))
        for k, col in TICK_COLS.items():
            _put(ws, f"{col}{r}", TICK if f.get(k) else None)
    for ref, text in zip(NOTE_CELLS, record["notes"]):
        _put(ws, ref, text or None)
    _put(ws, "C49", record.get("cmp_template") or None)
    _put(ws, "H60", record.get("abnormal_flights") or 0)
    wb.calculation.fullCalcOnLoad = True  # Excel works every formula out again when the file is opened
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---- the workbook's formulas ---------------------------------------------------------------------------------------

def delay_minutes(std: str, out: str) -> int:
    """X: OUT - STD; a difference of more than 12 hours is taken across midnight."""
    d = minutes(out) - minutes(std)
    if abs(d) > 720:
        return d - 1440 if d > 0 else d + 1440
    return d


def has_code(codes: str, code: int) -> bool:
    return f",{code}," in f",{codes},".lower()


def compute(record: dict) -> dict:
    rows, totals = [], {"sectors": 0, "air": 0, "block": 0, "seats": 0, "pax": 0, "delayed": 0}
    codes = {c: 0 for c in DELAY_CODES}
    cancelled = a319 = a320 = 0
    for f in record["flights"]:
        air = (minutes(f["on"]) - minutes(f["off"])) % 1440
        block = (minutes(f["in"]) - minutes(f["out"])) % 1440
        reg = (f["reg"] or "").upper()
        seats = SEATS.get(reg, "NA")
        eta = minutes(f["eet"]) + minutes(f["off"])
        delay = delay_minutes(f["std"], f["out"])
        is_cancelled = (f["delay_details"] or "").strip().upper() == "XXD"
        flag = 0 if is_cancelled else ("" if delay <= 15 else 1)
        rows.append({"air": air, "block": block, "seats": seats, "eta": eta % 1440, "metar_check": (eta - 60) % 1440,
                     "delay": delay, "delayed": flag})
        totals["sectors"] += 1 if f["from"] else 0
        totals["air"] += air
        totals["block"] += block
        totals["seats"] += seats if isinstance(seats, int) else 0
        totals["pax"] += f["pax"] or 0
        totals["delayed"] += 1 if flag == 1 else 0
        cancelled += 1 if is_cancelled else 0
        a319 += block if reg in A319 else 0
        a320 += block if reg in A320 else 0
        for c in DELAY_CODES:
            codes[c] += 1 if has_code(f["delay_codes"] or "", c) else 0
    scheduled = totals["sectors"]
    operated = scheduled - cancelled
    normal = operated - totals["delayed"]
    ops = {"scheduled": scheduled, "operated": operated, "normal": normal, "abnormal": record.get("abnormal_flights") or 0,
           "cancelled": cancelled, "delayed": totals["delayed"],
           "on_time": normal / operated if operated else None,
           "load_factor": totals["pax"] / totals["seats"] if totals["seats"] else None,
           "utilisation": totals["block"], "per_aircraft": totals["block"] / FLEET_FOR_UTILISATION,
           "a319": a319, "a320": a320}
    return {"rows": rows, "totals": totals, "delay_codes": {str(c): n for c, n in codes.items() if n}, "operational": ops}
