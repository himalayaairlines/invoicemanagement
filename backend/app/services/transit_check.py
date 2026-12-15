"""Transit check: a station's flight entries checked against H9's own monthly reports.

At Dhaka the CAAB taxes on a departing passenger depend on where the passenger is going: a point-to-point passenger
(Dhaka-Kathmandu) pays OW and FATT at the SAARC rates, a passenger connecting at Kathmandu to the Middle East pays
the higher rates of that destination. So the station enters, on each Dhaka-Kathmandu flight, the transit passengers
by onward sector; point-to-point passengers are the total POB less them.

Each month two H9 reports are imported:
- the transit report (e.g. TR_SEP.xlsx): a row per date, a column per onward sector ("TO DMM", "TO DXB" ...),
  a number or NIL;
- the POB report (e.g. POB_FOR_OCT_2026.xlsx): a sheet per month with SECTOR, FLT NO., DATE and POB columns; only the
  station's sector (DAC-KTM) is taken.
The check then compares, flight by flight: the POB, the transit passengers to each sector, the point-to-point
passengers (POB - transit), and the quantities on the OW and FATT tax lines, and lists every difference.
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import FlightLog, Station, TransitImport

# The stations where transit passengers are split by onward sector, with the sector of their departures checked
# against the POB report, and the sectors the transit report lists.
SPLIT_STATIONS = {"DAC": {"sector": ("DAC", "KTM"), "onward": ("DMM", "DXB", "DOH", "KWI", "RUH")}}
# Tax lines whose quantity is the point-to-point passengers, and those whose quantity is the connecting passengers.
P2P_LINES = {"CAAB_OW": "OW, SAARC", "CAAB_FATT": "FATT area 3 (SAARC)"}
TRANSIT_LINES = {"CAAB_OW_ASIA": "OW, outside SAARC (connecting)", "CAAB_FATT_AREA2": "FATT area 2 (outside SAARC, connecting)"}
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


class ReportError(ValueError):
    """month: the month the report is for, when it is not the month being checked (the page offers to switch)."""
    def __init__(self, message: str, month: date | None = None):
        super().__init__(message)
        self.month = month


def _report_month(days: list[date]) -> date | None:
    """The month most of a report's dates are in."""
    if not days:
        return None
    ym = [(d.year, d.month) for d in days]
    y, m = max(set(ym), key=ym.count)
    return date(y, m, 1)


def _not_this_month(what: str, month: date, days: list[date]) -> ReportError:
    found = _report_month(days)
    if found and found != month:
        return ReportError(f"This report is for {found:%B %Y}, not {month:%B %Y} (the month chosen at the top of the page). "
                           f"Import it into {found:%B %Y}.", found)
    return ReportError(f"No {what} of {month:%B %Y} were found.")


def _workbook(data: bytes):
    try:
        return load_workbook(io.BytesIO(data), data_only=True, read_only=False)
    except Exception:
        raise ReportError("The file could not be read. Save it as .xlsx and try again.") from None


def _day_in_month(v: Any, month: date) -> tuple[date | None, str | None]:
    """A date cell read as a day of the report's month. A date in another year but the same month is taken as that
    day of the month (the reports sometimes carry last year's date), with a warning."""
    if isinstance(v, datetime):
        v = v.date()
    if not isinstance(v, date):
        return None, None
    if v.month != month.month:
        return None, f"{v:%d %b %Y} is not in {month:%B %Y}: left out"
    d = date(month.year, month.month, v.day)
    return d, (f"{v:%d %b %Y} read as {d:%d %b %Y}" if v.year != month.year else None)


def _same_year(rows: int, warnings: list[str], month: date) -> None:
    """A date or two carrying last year is read as this year; a report whose dates are mostly of another year is the
    wrong year's report, and is refused rather than read into this month."""
    years = re.findall(r"\d{2} \w{3} (\d{4}) read as", " | ".join(warnings))
    if rows and len(years) * 2 > rows:
        other = max(set(years), key=years.count)
        raise ReportError(f"Most dates in this report are in {month:%B} {other}, not {month:%B %Y}. Import the {month:%B %Y} "
                          f"report, or import this one into {month:%B} {other}.", date(int(other), month.month, 1))


def _count(v: Any) -> int | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip().upper()
    if s in ("", "NIL", "-", "NA", "N/A"):
        return 0
    return int(s) if s.isdigit() else None


def parse_transit(data: bytes, month: date, station_code: str) -> tuple[list[dict], list[str]]:
    """Rows {date, sectors: {DMM: n, ...}} of a transit report, and warnings."""
    wb = _workbook(data)
    origin = SPLIT_STATIONS[station_code]["sector"][0]
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            cells = [(c.column, str(c.value).strip().upper()) for c in row if isinstance(c.value, str)]
            if not any(v.startswith("FROM") for _, v in cells) or not any(v.startswith("TO ") for _, v in cells):
                continue
            head_row = row[0].row
            from_col = next(col for col, v in cells if v.startswith("FROM"))
            sectors = {col: v[3:].strip() for col, v in cells if v.startswith("TO ") and re.fullmatch(r"[A-Z]{3}", v[3:].strip())}
            src = next(v for col, v in cells if v.startswith("FROM"))
            warnings = [] if origin in src else [f"The report is headed {src.title()}, not From {origin}"]
            out: dict[date, dict] = {}
            seen: list[date] = []
            for r in ws.iter_rows(min_row=head_row + 1):
                cell = next((c for c in r if c.column == from_col), None)
                if cell is None or cell.value is None:
                    continue
                if isinstance(cell.value, str) and cell.value.strip().upper().startswith("TOTAL"):
                    break
                if isinstance(cell.value, (date, datetime)):
                    seen.append(cell.value.date() if isinstance(cell.value, datetime) else cell.value)
                day, warn = _day_in_month(cell.value, month)
                if warn:
                    warnings.append(warn)
                if day is None:
                    if not warn:
                        warnings.append(f"Row {cell.row}: '{cell.value}' is not a date: left out")
                    continue
                counts = {}
                for c in r:
                    if c.column in sectors:
                        n = _count(c.value)
                        if n is None:
                            warnings.append(f"{day:%d %b}: '{c.value}' to {sectors[c.column]} is not a number: read as 0")
                            n = 0
                        counts[sectors[c.column]] = n
                entry = out.setdefault(day, {"date": day.isoformat(), "sectors": {s: 0 for s in sectors.values()}})
                for k, n in counts.items():
                    entry["sectors"][k] += n
            if not out:
                raise _not_this_month(f"dates under '{src.title()}'", month, seen)
            _same_year(len(out), warnings, month)
            return sorted(out.values(), key=lambda e: e["date"]), warnings
    raise ReportError("This is not a transit report: no row with 'FROM ...' and 'TO ...' columns was found.")


def _sheet_for(wb, month: date):
    want = f"{MONTHS[month.month - 1]}{month.year}"
    for ws in wb.worksheets:
        name = re.sub(r"[^A-Z0-9]", "", ws.title.upper()).replace("JUNE", "JUN").replace("JULY", "JUL").replace("SEPT", "SEP")
        if name == want:
            return ws
    return None


def parse_pob(data: bytes, month: date, station_code: str) -> tuple[list[dict], list[str]]:
    """Rows {date, flight, pob} of the station's sector in a POB report, and warnings."""
    wb = _workbook(data)
    a, b = SPLIT_STATIONS[station_code]["sector"]
    ws = _sheet_for(wb, month)
    sheets = [ws] if ws is not None else wb.worksheets
    warnings = [] if ws is not None else [f"No sheet named {MONTHS[month.month - 1]} {month.year}: every sheet was searched"]
    rows: list[dict] = []
    seen: list[date] = []
    for sheet in sheets:
        head = None
        for r in sheet.iter_rows():
            texts = {c.column: str(c.value).strip().upper() for c in r if isinstance(c.value, str)}
            if head is None:
                if "SECTOR" in texts.values() and "POB" in texts.values():
                    head = {v: col for col, v in texts.items()}
                    flt_col = next((col for v, col in head.items() if v.startswith("FLT")), None)
                    date_cols = [col for col, v in texts.items() if v == "DATE"]
                continue
            sector_cell = next((c for c in r if c.column == head["SECTOR"]), None)
            sector = re.sub(r"\s", "", str(sector_cell.value or "")).upper() if sector_cell else ""
            if sector != f"{a}-{b}":
                continue
            by_col = {c.column: c.value for c in r}
            raw_date = next((by_col.get(col) for col in reversed(date_cols) if isinstance(by_col.get(col), (date, datetime))), None)
            if raw_date is not None:
                seen.append(raw_date.date() if isinstance(raw_date, datetime) else raw_date)
            day, warn = _day_in_month(raw_date, month) if raw_date is not None else (None, None)
            flight = re.sub(r"\s", "", str(by_col.get(flt_col) or "")).upper().split("-")[0]
            if raw_date is None:
                shown = next((by_col.get(col) for col in reversed(date_cols) if by_col.get(col)), "")
                warnings.append(f"{sheet.title.strip()} row {sector_cell.row}: {flight} date '{shown}' is not a date: left out")
                continue
            if day is None:
                continue
            if warn:
                warnings.append(warn)
            pob = by_col.get(head["POB"])
            if not isinstance(pob, (int, float)):
                warnings.append(f"{day:%d %b} {flight}: POB '{pob}' is not a number: left out")
                continue
            rows.append({"date": day.isoformat(), "flight": flight, "pob": int(pob)})
    if not rows:
        raise _not_this_month(f"{a}-{b} flights in the POB report", month, seen)
    _same_year(len(rows), warnings, month)
    return sorted(rows, key=lambda e: (e["date"], e["flight"])), warnings


def parse_h9_detail(data: bytes, month: date, station_code: str) -> tuple[list[dict], list[dict], list[str]]:
    """H9's one monthly DAC detail sheet ("MONTH OF OCT"): a row per date with the transit passengers by where they
    connect from/to (FROM DMM, FROM DOH ... : outside SAARC), TO KTM (SAARC, point to point), the total transit and the
    total POB. Returns the transit rows {date, sectors}, the POB rows {date, flight, pob} and warnings."""
    wb = _workbook(data)
    origin, dest = SPLIT_STATIONS[station_code]["sector"]
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            cells = {c.column: re.sub(r"\s+", " ", str(c.value).strip().upper()) for c in row if isinstance(c.value, str)}
            pob_col = next((col for col, v in cells.items() if v.replace(" ", "") == "TOTALPOB"), None)
            first = next((col for col, v in cells.items() if v.startswith(f"FROM {origin}")), None)
            if pob_col is None or first is None:
                continue
            head_row = row[0].row
            fl = re.search(r"\((?:H9\s*)?(\d{3,4})\)", cells[first])
            flight = f"H9{fl.group(1)}" if fl else ""
            onward = {col: v[5:].strip()[:3] for col, v in cells.items() if v.startswith("FROM ") and col != first}
            saarc_col = next((col for col, v in cells.items() if v == f"TO {dest}"), None)
            total_col = next((col for col, v in cells.items() if v.startswith("TOTAL TRANSIT")), None)
            warnings: list[str] = []
            transit: list[dict] = []
            pobs: list[dict] = []
            seen: list[date] = []
            for r in ws.iter_rows(min_row=head_row + 1):
                by = {c.column: c.value for c in r}
                v = by.get(first)
                if v is None:
                    continue
                if isinstance(v, str) and v.strip().upper().startswith("TOTAL"):
                    break
                if isinstance(v, str):
                    try:
                        v = datetime.strptime(f"{v.strip()}-{month.year}", "%d-%b-%Y")
                    except ValueError:
                        warnings.append(f"Row {r[0].row}: '{v}' is not a date: left out")
                        continue
                if isinstance(v, (date, datetime)):
                    seen.append(v.date() if isinstance(v, datetime) else v)
                day, warn = _day_in_month(v, month)
                if warn:
                    warnings.append(warn)
                if day is None:
                    continue
                sectors = {}
                for col, code in onward.items():
                    n = 0 if by.get(col) is None else _count(by.get(col))
                    if n is None:
                        warnings.append(f"{day:%d %b}: '{by.get(col)}' from {code} is not a number: read as 0")
                        n = 0
                    sectors[code] = sectors.get(code, 0) + n
                pob = _count(by.get(pob_col))
                if pob is None:
                    warnings.append(f"{day:%d %b}: total POB '{by.get(pob_col)}' is not a number: left out")
                    continue
                connecting = sum(sectors.values())
                total = _count(by.get(total_col)) if total_col else None
                if total is not None and total != connecting:
                    warnings.append(f"{day:%d %b}: the sectors add up to {connecting} transit, the sheet's total says {total}")
                saarc = _count(by.get(saarc_col)) if saarc_col else None
                if saarc is not None and saarc + connecting != pob:
                    warnings.append(f"{day:%d %b}: TO {dest} {saarc} + transit {connecting} = {saarc + connecting}, total POB is {pob}")
                transit.append({"date": day.isoformat(), "sectors": sectors})
                pobs.append({"date": day.isoformat(), "flight": flight, "pob": pob})
            if not transit:
                raise _not_this_month(f"dates under 'From {origin}'", month, seen)
            _same_year(len(transit), warnings, month)
            return transit, pobs, warnings
    raise ReportError(f"This is not H9's DAC detail: no row with 'FROM {origin} (...)' and 'TOTAL POB' columns was found.")


def _flight_key(n: str) -> str:
    """H9 679, H9679 and 679 are the same flight."""
    digits = re.sub(r"\D", "", n.upper().replace("H9", "", 1))
    return digits.lstrip("0") or digits


def check(db: Session, station: Station, month: date) -> dict:
    cfg = SPLIT_STATIONS[station.code]
    a, b = cfg["sector"]
    imports = {i.kind: i for i in db.execute(select(TransitImport).where(
        TransitImport.station_id == station.id, TransitImport.month == month)).scalars()}
    end = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
    logs = db.execute(select(FlightLog).where(FlightLog.station_id == station.id, FlightLog.operating_date >= month,
                                              FlightLog.operating_date < end).order_by(FlightLog.operating_date)).scalars().all()
    deps = [lg for lg in logs if (lg.route_to or "").upper() == b and lg.movement == "DEP"]
    transit = {r["date"]: r["sectors"] for r in imports["TRANSIT"].rows} if "TRANSIT" in imports else None
    pob_rows = imports["POB"].rows if "POB" in imports else None
    sectors = sorted(set(cfg["onward"]) | {k for t in (transit or {}).values() for k in t} |
                     {k for lg in deps for k in (lg.transit_sectors or {})}, key=lambda s: (s not in cfg["onward"], cfg["onward"].index(s) if s in cfg["onward"] else 0, s))

    issues: list[dict] = []
    flights: list[dict] = []
    matched_pob: set[int] = set()

    def issue(level: str, day: str, flight: str, what: str, log_id: str | None = None, kind: str = "",
              expected: Any = None, entered: Any = None):
        """A difference found. key names it the same way each time the check runs, so its resolution status stays
        with it. expected: the figure from H9's reports (or worked out); entered: the station's figure."""
        variance = entered - expected if isinstance(expected, int) and isinstance(entered, int) else None
        issues.append({"key": f"{day}|{_flight_key(flight) if flight else ''}|{kind}", "kind": kind, "level": level,
                       "date": day, "flight": flight, "message": what, "flight_log_id": log_id,
                       "expected": expected, "entered": entered, "variance": variance})

    for lg in deps:
        day = lg.operating_date.isoformat()
        flight = lg.flight_number
        entered = {k: int(v) for k, v in (lg.transit_sectors or {}).items()}
        e_transit = sum(entered.values()) if entered else (lg.pax_transit or 0)
        e_pob = lg.pax_pob
        e_p2p = None if e_pob is None else e_pob - e_transit
        report_pob = None
        if pob_rows is not None:
            for i, r in enumerate(pob_rows):
                if i not in matched_pob and r["date"] == day and _flight_key(r["flight"]) == _flight_key(flight):
                    matched_pob.add(i)
                    report_pob = r["pob"]
                    break
            if report_pob is None:
                for i, r in enumerate(pob_rows):
                    if i not in matched_pob and r["date"] == day:
                        matched_pob.add(i)
                        report_pob = r["pob"]
                        break
        r_sectors = transit.get(day) if transit is not None else None
        r_transit = None if transit is None else sum((r_sectors or {}).values())
        r_p2p = None if report_pob is None or r_transit is None else report_pob - r_transit
        lid = str(lg.id)

        if e_pob is None:
            issue("error", day, flight, "Total POB is not entered", lid, "pob", report_pob, None)
        elif report_pob is None and pob_rows is not None:
            issue("error", day, flight, f"Not in the POB report ({a}-{b} on {lg.operating_date:%d %b})", lid, "pob-missing", None, e_pob)
        elif report_pob is not None and e_pob != report_pob:
            issue("error", day, flight, f"POB entered {e_pob}, POB report {report_pob} (difference {e_pob - report_pob:+d})", lid,
                  "pob", report_pob, e_pob)
        if transit is not None:
            # Outside SAARC is entered as one figure in the grid: compared with the report's total for the date.
            # Where the onward sectors were entered (earlier flights), each sector is compared as well.
            if not entered and (r_transit or 0) != e_transit:
                issue("error", day, flight, f"Transit pax (outside SAARC) entered {e_transit}, H9 transit report {r_transit or 0} "
                                            f"(difference {e_transit - (r_transit or 0):+d})", lid, "transit", r_transit or 0, e_transit)
            for s in (sectors if entered else []):
                ev, rv = entered.get(s, 0), (r_sectors or {}).get(s, 0)
                if ev != rv:
                    issue("error", day, flight, f"Transit to {s}: entered {ev}, transit report {rv} (difference {ev - rv:+d})", lid,
                          f"transit-{s}", rv, ev)
            if r_sectors is None and e_transit and entered:
                issue("error", day, flight, f"{e_transit} transit passenger(s) entered, but the transit report has no transit on this date", lid,
                      "transit-none", 0, e_transit)
        if e_p2p is not None and r_p2p is not None and e_p2p != r_p2p:
            # Non-transit pax of a flight = its total POB - its transit pax: the station's figures against H9's.
            issue("error", day, flight, f"Non-transit pax: entered {e_p2p} (POB {e_pob} - transit {e_transit}), "
                                        f"H9 {r_p2p} (POB report {report_pob} - transit report {r_transit}) "
                                        f"(difference {e_p2p - r_p2p:+d})", lid, "p2p", r_p2p, e_p2p)
        # The tax lines follow the split: a different quantity is shown to check (it may be an exempt passenger).
        services = {s.service_code: s for s in lg.services}
        # SAARC (point-to-point) passengers: infants are not head-counted at Dhaka, so they are not in the POB at all.
        e_saarc = None if e_p2p is None else max(0, e_p2p)
        # The station may type its own SAARC figure: it must agree with POB - outside SAARC.
        if lg.pax_saarc is not None and e_saarc is not None and lg.pax_saarc != e_saarc:
            issue("error", day, flight, f"SAARC passengers typed {lg.pax_saarc}, but Total POB {e_pob} - outside SAARC {e_transit} "
                                        f"= {e_saarc}", lid, "saarc", e_saarc, lg.pax_saarc)
        for code, label in {**P2P_LINES, **TRANSIT_LINES}.items():
            s = services.get(code)
            want = e_saarc if code in P2P_LINES else e_transit
            if want is None:
                continue
            have = 0 if s is None or s.not_used else int(s.quantity)
            if have != want:
                who = "SAARC passengers (POB - outside SAARC)" if code in P2P_LINES else "outside SAARC (connecting) passengers"
                issue("check", day, flight, f"{label}: quantity {have}, but {who} are {want} (fine if the difference is exempt passengers)", lid,
                      f"line-{code}", want, have)
        flights.append({"flight_log_id": lid, "date": day, "flight": flight, "status": lg.status,
                        "entered": {"pob": e_pob, "transit": e_transit, "p2p": e_p2p, "sectors": entered,
                                    "infant": lg.pax_infant or 0, "saarc": lg.pax_saarc if lg.pax_saarc is not None else e_saarc,
                                    "saarc_typed": lg.pax_saarc is not None},
                        "report": {"pob": report_pob, "transit": r_transit, "p2p": r_p2p, "sectors": r_sectors},
                        "lines": {c: (0 if sv.not_used else int(sv.quantity)) for c, sv in services.items() if c.startswith("CAAB_")},
                        "errors": sum(1 for x in issues if x["flight_log_id"] == lid and x["level"] == "error")})

    entered_days = {lg.operating_date.isoformat() for lg in deps}
    for i, r in enumerate(pob_rows or []):
        if i not in matched_pob:
            issue("error", r["date"], r["flight"], f"In the POB report ({r['pob']} POB) but no {a}-{b} departure is entered in the system",
                  None, "not-entered", r["pob"], None)
    for day, s in (transit or {}).items():
        if day not in entered_days and sum(s.values()):
            issue("error", day, "", f"The transit report has {sum(s.values())} transit passenger(s) on this date, but no {a}-{b} departure is entered",
                  None, "transit-not-entered", sum(s.values()), None)

    seen: dict[str, int] = {}
    for x in issues:   # two flights with the same number on one day: keep their keys apart
        n = seen[x["key"]] = seen.get(x["key"], 0) + 1
        if n > 1:
            x["key"] += f"#{n}"
    issues.sort(key=lambda x: (x["date"], x["flight"], x["level"] != "error"))
    return {
        "month": month.isoformat(), "sector": f"{a}-{b}", "sectors": sectors,
        "imports": {k: {"file_name": i.file_name, "uploaded_at": i.uploaded_at.isoformat(), "rows": len(i.rows), "warnings": i.warnings}
                    for k, i in imports.items()},
        "flights": flights, "issues": issues,
        "errors": sum(1 for x in issues if x["level"] == "error"), "checks": sum(1 for x in issues if x["level"] == "check"),
    }
