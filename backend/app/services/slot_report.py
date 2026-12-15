"""FOCS, Main calculation: the monthly GROUND TIME / SLOT UTILIZATION report, in the dispatch team's own workbook format
(slot_template.xlsx, from GROUND_TIME__SLOT_UTILIZATION_OCT_2026.xlsx), and the Dubai check it is used for.

The workbook, one row per sector (times in UTC):
  A DATE, B FLT NO, C FROM, D TO, E STD, F STA, G rescheduled time (red, no heading), H A/C (list 9N-AJK, 9N-ALM,
  9N-ALV, 9N-ALW), I DC (door close), J O (off block), K OFF, L ON, M IN (on block),
  N GROUND TIME = J(next row) - M, on a sector whose next row is the aircraft's return leg (the ground time at the
     outstation), formatted [h]:mm:ss; a remark instead (yellow, N:P merged) on a return to base or a maintenance
     flight, which has no return leg.
  O Arrv BeFore = F - M (on block before STA), P Late Arrival = M - F (on block after STA; "ARR AFTER").
The workbook's trick for midnight: an off-block (or on-block) time after midnight is typed as 1 Jan 1900 hh:mm, that is
one day plus the time, so J - M and M - F come out right across midnight. Here every difference is taken the same way:
across midnight when the times are on either side of it.

Dubai (dnata, Annex B): on each KTM-DXB / DXB-KTM turnaround
  - 1.13 late arrival (ATA against STA): 16-59 min 10%, 60-120 min 30%, 121-240 min 40%, 241 min or more 50%
    of the handling charge;
  - 1.14 grounded one or more hours longer than the scheduled ground time (STD of the return leg - STA): 15% of the
    handling charge per hour, capped at 3 hours. Counted in whole hours: 1:00-1:59 longer is 1 hour.
  The DXB flight log (the dnata invoice as entered) is checked against these: the late-arrival line and the hours
  on the "grounded longer" line.
"""
from __future__ import annotations

import io
import re
import uuid
from copy import copy
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.styles import Alignment, PatternFill
from openpyxl.worksheet.cell_range import MultiCellRange
from sqlalchemy import select
from sqlalchemy.orm import Session

TEMPLATE = Path(__file__).resolve().parent.parent / "slot_template.xlsx"
TIME_FIELDS = ("std", "sta", "resched", "dc", "out", "off", "on", "in")
FIELDS = ("date", "flight", "from", "to", "std", "sta", "resched", "reg", "dc", "out", "off", "on", "in", "note")
LABELS = {"date": "DATE", "flight": "FLT NO", "from": "FROM", "to": "TO", "std": "STD", "sta": "STA", "resched": "Rescheduled",
          "reg": "A/C", "dc": "DC", "out": "O", "off": "OFF", "on": "ON", "in": "IN", "note": "Remark"}
HEAD = {"DATE": "date", "FLT NO": "flight", "FROM": "from", "TO": "to", "STD": "std", "STA": "sta", "A/C": "reg", "DC": "dc",
        "O": "out", "OUT": "out", "OFF": "off", "ON": "on", "IN": "in"}
LATE_BANDS = [(16, 59, "DN_LATE_16", 10), (60, 120, "DN_LATE_60", 30), (121, 240, "DN_LATE_121", 40), (241, 10 ** 6, "DN_LATE_241", 50)]
YELLOW = PatternFill("solid", fgColor="FFFFFF00")
BASE = "KTM"


class SlotError(ValueError):
    pass


# ------------------------------------------------------------------------------------------------- times

def hhmm(v: Any) -> str:
    """'hh:mm' of a cell: a time, a 1 Jan 1900 date-time (the workbook's after-midnight trick), a fraction of a day."""
    if v is None or v == "":
        return ""
    if isinstance(v, datetime):
        return f"{v.hour:02d}:{v.minute:02d}"
    if isinstance(v, time):
        return f"{v.hour:02d}:{v.minute:02d}"
    if isinstance(v, timedelta):
        m = round(v.total_seconds() / 60) % 1440
        return f"{m // 60:02d}:{m % 60:02d}"
    if isinstance(v, (int, float)):
        m = round((float(v) % 1) * 1440) % 1440
        return f"{m // 60:02d}:{m % 60:02d}"
    s = str(v).strip()
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})(?::\d{2})?", s)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    m = re.fullmatch(r"(\d{2})(\d{2})", s)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return f"{m.group(1)}:{m.group(2)}"
    return ""


def mins(t: str) -> int | None:
    if not t:
        return None
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def after(a: int, b: int) -> int:
    """Minutes from a to the next b (b is later; across midnight when b is earlier on the clock)."""
    return (b - a) % 1440


def signed(a: int, b: int) -> int:
    """b - a in minutes, taken across midnight when the times are more than 12 hours apart."""
    d = (b - a) % 1440
    return d - 1440 if d > 720 else d


def fmt(m: int | None) -> str:
    if m is None:
        return ""
    sign = "-" if m < 0 else ""
    m = abs(m)
    return f"{sign}{m // 60}:{m % 60:02d}"


# ------------------------------------------------------------------------------------------------- reading

def _day(v: Any) -> str:
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v or "").strip()
    for f in ("%d-%b-%y", "%d-%b-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, f).date().isoformat()
        except ValueError:
            pass
    return ""


def parse(data: bytes) -> tuple[list[dict], list[str]]:
    """The rows of a slot report workbook, and warnings."""
    try:
        wb = load_workbook(io.BytesIO(data))
    except Exception:
        raise SlotError("The file could not be read. Save it as .xlsx and try again.") from None
    for ws in wb.worksheets:
        head_row, cols = None, {}
        for r in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 15)):
            names = {c.column: HEAD.get(str(c.value).strip().upper()) for c in r if isinstance(c.value, str)}
            names = {k: v for k, v in names.items() if v}
            if {"date", "flight", "sta", "in"} <= set(names.values()):
                head_row, cols = r[0].row, {v: k for k, v in names.items()}
                break
        if head_row is None:
            continue
        sta_col = cols["sta"]
        resched_col = sta_col + 1 if sta_col + 1 not in cols.values() else None   # the unheaded red column after STA
        gt_col = next((c.column for c in ws[head_row] if str(c.value or "").strip().upper() == "GROUND TIME"), None)
        rows, warnings = [], []
        for r in ws.iter_rows(min_row=head_row + 1):
            by = {c.column: c.value for c in r}
            if all(by.get(c) in (None, "") for c in cols.values()):
                continue
            row = {f: "" for f in FIELDS}
            row["date"] = _day(by.get(cols["date"]))
            for f in ("flight", "from", "to", "reg"):
                row[f] = str(by.get(cols.get(f, -1)) or "").strip().upper()
            for f in ("std", "sta", "dc", "out", "off", "on", "in"):
                row[f] = hhmm(by.get(cols.get(f, -1)))
            if resched_col:
                row["resched"] = hhmm(by.get(resched_col))
            note = by.get(gt_col) if gt_col else None
            if isinstance(note, str) and not note.startswith("="):
                row["note"] = note.strip()[:120]
            if not row["date"]:
                warnings.append(f"Row {r[0].row}: '{by.get(cols['date'])}' is not a date: left out")
                continue
            row["id"] = uuid.uuid4().hex[:10]
            rows.append(row)
        if not rows:
            raise SlotError("No flights were found under the headings.")
        return rows, warnings
    raise SlotError("This is not a slot report: no row with DATE, FLT NO, STA and IN headings was found.")


# ------------------------------------------------------------------------------------------------- the workbook's formulas

def turns_back(rows: list[dict], i: int) -> bool:
    """The next row is this aircraft's return leg from where this sector went (so N carries the ground time there)."""
    if i + 1 >= len(rows) or rows[i]["note"]:
        return False
    a, b = rows[i], rows[i + 1]
    # The ground time is the one at the outstation: none is worked out on the leg back to Kathmandu.
    return a["to"] != BASE and b["from"] == a["to"] and (not a["reg"] or not b["reg"] or a["reg"] == b["reg"])


def compute(rows: list[dict]) -> list[dict]:
    """Per row: ground_time (N), arr_before (O), late (P), in minutes, as the workbook works them out."""
    out = []
    for i, r in enumerate(rows):
        c: dict[str, Any] = {"ground_time": None, "arr_before": None, "late": None}
        m_in, m_sta = mins(r["in"]), mins(r["sta"])
        if turns_back(rows, i) and m_in is not None and mins(rows[i + 1]["out"]) is not None:
            c["ground_time"] = after(m_in, mins(rows[i + 1]["out"]))
        if m_in is not None and m_sta is not None and not r["note"]:     # a remark row (RTB, maintenance) has neither
            d = signed(m_sta, m_in)
            if d < 0:
                c["arr_before"] = -d
            else:
                c["late"] = d
        out.append(c)
    return out


# ------------------------------------------------------------------------------------------------- writing the workbook

def _serial(m: int) -> Any:
    """A time of day, or one past midnight as the workbook types it: 1 Jan 1900 hh:mm (one day plus the time)."""
    days, m = divmod(m, 1440)
    t = time(m // 60, m % 60)
    return t if days == 0 else datetime(1900, 1, days) + timedelta(hours=t.hour, minutes=t.minute)


def build(rows: list[dict]) -> bytes:
    """The month in the workbook's own format: the same columns, styles, list and formulas."""
    wb = load_workbook(TEMPLATE)
    ws = wb.active
    proto = {c.column_letter: c for c in ws[2]}
    styles = {k: (copy(c.font), copy(c.fill), copy(c.border), copy(c.alignment), c.number_format, copy(c.protection))
              for k, c in proto.items()}
    # Minutes on the workbook's running clock for F, M and J of each row: shifted a day where a difference crosses midnight.
    f_s = [mins(r["sta"]) for r in rows]
    m_s = [mins(r["in"]) for r in rows]
    j_s = [mins(r["out"]) for r in rows]
    for i in range(len(rows)):
        if f_s[i] is not None and m_s[i] is not None:
            d = signed(f_s[i], m_s[i])
            if d >= 0 and m_s[i] < f_s[i]:
                m_s[i] += 1440            # late across midnight: IN typed as the next day
            elif d < 0 and f_s[i] < m_s[i]:
                f_s[i] += 1440            # early across midnight: STA typed as the next day
    for i in range(len(rows) - 1):
        if turns_back(rows, i) and m_s[i] is not None and j_s[i + 1] is not None:
            while j_s[i + 1] < m_s[i]:
                j_s[i + 1] += 1440        # off block after midnight: 1 Jan 1900 hh:mm
    for i, r in enumerate(rows):
        n = i + 2
        for col, (font, fill, border, align, numfmt, prot) in styles.items():
            cell = ws[f"{col}{n}"]
            cell.font, cell.fill, cell.border, cell.alignment, cell.number_format, cell.protection = \
                copy(font), copy(fill), copy(border), copy(align), numfmt, copy(prot)
        ws[f"A{n}"] = datetime.fromisoformat(r["date"]) if r["date"] else None
        ws[f"B{n}"], ws[f"C{n}"], ws[f"D{n}"], ws[f"H{n}"] = r["flight"] or None, r["from"] or None, r["to"] or None, r["reg"] or None
        for col, f in (("E", "std"), ("G", "resched"), ("I", "dc"), ("K", "off"), ("L", "on")):
            ws[f"{col}{n}"] = _serial(mins(r[f])) if r[f] else None
        ws[f"F{n}"] = _serial(f_s[i]) if f_s[i] is not None else None
        ws[f"M{n}"] = _serial(m_s[i]) if m_s[i] is not None else None
        ws[f"J{n}"] = _serial(j_s[i]) if j_s[i] is not None else None
        if r["note"]:
            ws[f"N{n}"] = r["note"]
            ws.merge_cells(f"N{n}:P{n}")
            for col in "ABCN":
                ws[f"{col}{n}"].fill = copy(YELLOW)
            ws[f"N{n}"].alignment = Alignment(horizontal="center")
            continue
        if turns_back(rows, i) and m_s[i] is not None and j_s[i + 1] is not None:
            ws[f"N{n}"] = f"=J{n + 1}-M{n}"
        if f_s[i] is not None and m_s[i] is not None:
            if m_s[i] < f_s[i]:
                ws[f"O{n}"] = f"=F{n}-M{n}"
            else:
                ws[f"P{n}"] = f"=M{n}-F{n}"
    ws.data_validations.dataValidation[0].sqref = MultiCellRange(f"H2:H{max(2, len(rows) + 1)}")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ------------------------------------------------------------------------------------------------- Dubai

def _flight_key(n: str) -> str:
    digits = re.sub(r"\D", "", re.sub(r"^(HIM|H9)", "", n.upper()))
    return digits.lstrip("0") or digits


def late_band(minutes: int | None) -> tuple[str | None, int]:
    if minutes is None:
        return None, 0
    for lo, hi, code, pct in LATE_BANDS:
        if lo <= minutes <= hi:
            return code, pct
    return None, 0


def dubai(db: Session, rows: list[dict], station_code: str = "DXB", station=None) -> dict:
    """Each turnaround at Dubai from the slot report, and the DXB flight log (the dnata invoice as entered) against it."""
    from zoneinfo import ZoneInfo

    from ..models import FlightLog, Station
    from .flights import station_services
    if station is None:
        station = db.execute(select(Station).where(Station.code == station_code, Station.is_demo.is_(False))).scalar_one_or_none() \
            or db.execute(select(Station).where(Station.code == station_code)).scalar_one_or_none()
    turns = []
    for i, r in enumerate(rows):
        if r["to"] != station_code or not turns_back(rows, i):
            continue
        back = rows[i + 1]
        sta, ata, std, atd = mins(r["sta"]), mins(r["in"]), mins(back["std"]), mins(back["out"])
        if None in (sta, ata, std, atd):
            continue
        late = signed(sta, ata)
        late = max(late, 0)
        sched_gt = after(sta, std)
        actual_gt = after(ata, atd)
        extended = actual_gt - sched_gt
        hours = min(3, extended // 60) if extended >= 60 else 0
        band, pct = late_band(late)
        # The arrival in Dubai time: the report is in UTC; the arrival is after the departure.
        dep_utc = datetime.fromisoformat(r["date"]) + timedelta(minutes=mins(r["std"]) or 0)
        arr_utc = dep_utc + timedelta(minutes=after(mins(r["std"]) or 0, ata))
        tz = ZoneInfo("Asia/Dubai")
        arr_local = arr_utc.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)
        turns.append({"date": r["date"], "arr_flight": r["flight"], "dep_flight": back["flight"], "reg": r["reg"] or back["reg"],
                      "local_date": arr_local.date().isoformat(), "sta": r["sta"], "ata": r["in"], "std": back["std"], "atd": back["out"],
                      "late_min": late, "late_band": band, "late_pct": pct, "scheduled_gt": sched_gt, "actual_gt": actual_gt,
                      "extended": extended, "grounded_hours": hours})
    if station is None:
        return {"station": None, "turns": turns, "issues": []}
    days = {date.fromisoformat(t["local_date"]) for t in turns}
    logs = []
    if days:
        logs = db.execute(select(FlightLog).where(FlightLog.station_id == station.id,
                                                  FlightLog.operating_date >= min(days) - timedelta(days=1),
                                                  FlightLog.operating_date <= max(days) + timedelta(days=1))).scalars().all()
    rates: dict[date, dict] = {}
    issues = []
    for t in turns:
        d = date.fromisoformat(t["local_date"])
        keys = {_flight_key(t["arr_flight"]), _flight_key(t["dep_flight"])}
        near = [lg for lg in logs if _flight_key(lg.flight_number) in keys and abs((lg.operating_date - d).days) <= 1]
        best = min((abs((lg.operating_date - d).days) for lg in near), default=None)
        mine = [lg for lg in near if abs((lg.operating_date - d).days) == best]
        lines: dict[str, Decimal] = {}
        for lg in mine:
            for s in lg.services:
                if not s.not_used and s.quantity > 0:
                    lines[s.service_code] = lines.get(s.service_code, Decimal(0)) + s.quantity
        logged_band = next((code for _, _, code, _ in LATE_BANDS if code in lines), None)
        logged_hours = int(lines.get("DN_GROUNDED", 0))
        if d not in rates:
            rates[d] = {s["code"]: Decimal(s["rate"]) for s in station_services(db, station.id, d) if s["code"].startswith("DN_TURN")}
        turn_code = "DN_TURN_A319" if t["reg"] == "9N-AJK" else "DN_TURN_A320"
        turn_rate = rates[d].get(turn_code)
        expected_amount = None if turn_rate is None else (turn_rate * (t["late_pct"] + 15 * t["grounded_hours"]) / 100).quantize(Decimal("0.01"))
        t.update({"in_flight_log": bool(mine), "flight_log_ids": [str(lg.id) for lg in mine], "logged_band": logged_band,
                  "logged_hours": logged_hours, "turn_rate": None if turn_rate is None else f"{turn_rate:.2f}",
                  "expected_amount": None if expected_amount is None else f"{expected_amount:.2f}"})
        problems = []
        if t["scheduled_gt"] < 30:
            problems.append(f"scheduled ground time {fmt(t['scheduled_gt'])} (STA {t['sta']}, STD {t['std']}): check the times in the slot report")
        if not mine:
            problems.append("not in the DXB flight log")
        else:
            if (t["late_band"] or "") != (logged_band or ""):
                problems.append(f"late arrival {t['late_min']} min: expected {label(t['late_band'])}, logged {label(logged_band)}")
            if t["grounded_hours"] != logged_hours:
                problems.append(f"extended ground time {fmt(t['extended'])} (scheduled {fmt(t['scheduled_gt'])}, actual "
                                f"{fmt(t['actual_gt'])}): expected {t['grounded_hours']} h, logged {logged_hours} h")
        t["problems"] = problems
        if problems:
            issues.append(t)
    return {"station": {"id": str(station.id), "code": station.code}, "turns": turns, "issues": issues}


def label(band: str | None) -> str:
    return {None: "none", "DN_LATE_16": "10% (16-59 min)", "DN_LATE_60": "30% (60-120 min)", "DN_LATE_121": "40% (121-240 min)",
            "DN_LATE_241": "50% (241 min or more)"}.get(band, band or "none")


# ------------------------------------------------------------------------------------------------- editing on the page

def with_ids(rows: list[dict]) -> bool:
    """Give each row an id (rows saved before ids were kept): True when any was added."""
    added = False
    for r in rows:
        if not r.get("id"):
            r["id"] = uuid.uuid4().hex[:10]
            added = True
    return added


def clean_rows(raw: list[dict], month: date) -> tuple[list[dict], list[dict]]:
    """Rows typed on the page, checked: (rows, errors [{index, field, message}])."""
    rows, errors = [], []
    prefix = month.isoformat()[:7]
    for i, r in enumerate(raw):
        row = {"id": str(r.get("id") or uuid.uuid4().hex[:10])[:20]}
        for f in FIELDS:
            v = str(r.get(f) or "").strip()
            if f in TIME_FIELDS:
                t = hhmm(v) if v else ""
                if v and not t:
                    errors.append({"index": i, "field": f, "message": f"{LABELS[f]}: use HH:MM (24 hours)"})
                row[f] = t
            elif f == "date":
                d = _day(v)
                if not d:
                    errors.append({"index": i, "field": f, "message": "DATE: use a date such as 2026-10-01"})
                elif not d.startswith(prefix):
                    errors.append({"index": i, "field": f, "message": f"DATE: {d} is not in {month:%B %Y}"})
                row[f] = d
            elif f == "note":
                row[f] = v[:120]
            else:
                row[f] = v.upper()[:12]
        rows.append(row)
    return rows, errors


def changes(old: list[dict], new: list[dict]) -> list[dict]:
    """Box by box: what changed, which rows were added and which removed."""
    before = {r["id"]: r for r in old}
    after_ = {r["id"]: r for r in new}
    out = []
    name = lambda r: f"{r.get('date', '')} {r.get('flight', '')} {r.get('from', '')}-{r.get('to', '')}".strip()
    for r in new:
        o = before.get(r["id"])
        if o is None:
            out.append({"row": name(r), "field": "", "from": "", "to": "row added"})
            continue
        for f in FIELDS:
            if (o.get(f) or "") != (r.get(f) or ""):
                out.append({"row": name(r), "field": LABELS[f], "from": o.get(f) or "", "to": r.get(f) or ""})
    for r in old:
        if r["id"] not in after_:
            out.append({"row": name(r), "field": "", "from": "", "to": "row removed"})
    return out
