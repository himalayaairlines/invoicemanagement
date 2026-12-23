"""The admin team's discrepancy record: discrepancies raised with airports, handling agents and authorities, the
credit note expected, what came of it, and a dashboard of amounts raised and recovered per year (in USD at the
exchange rates kept with the record)."""
from __future__ import annotations

import io
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DiscrepancyRecord, FxRate

CENT = Decimal("0.01")
OUTCOMES = {
    "OPEN": "Open, waiting for a reply",
    "NO_RESPONSE": "No response",
    "AGREED": "Agreed, to be settled",
    "CREDIT_RECEIVED": "Credit note received",
    "SETTLED": "Settled / adjusted in another invoice",
    "PARTLY": "Partly recovered",
    "REJECTED": "Rejected",
    "CLOSED": "Closed, nothing recovered",
}
RECOVERED = ("CREDIT_RECEIVED", "SETTLED", "PARTLY")
# Who a discrepancy is usually raised with, and their station: used when the record names no station.
PARTY_STATION = {"MATAR": "DOH", "QAS": "DOH", "AMBU": "DOH", "DNATA": "DXB", "DUBAI AIRPORTS": "DXB", "TIA": "KTM", "CAAN": "KTM",
                 "NAC": "KTM", "NTB": "KTM", "GACA": "RUH", "RAC": "RUH", "SGS": "RUH", "DACO": "DMM", "POS": "KUL", "KLIA": "KUL",
                 "BIMAN": "DAC", "CAAB": "DAC"}
HEADERS = ["Date Raised", "Discrepancy Raised to", "Discrepancy", "Action Taken", "Status", "Expected Credit Note Amt",
           "Credit Note (if applicable or if issued)"]


class RecordError(ValueError):
    pass


def money(text: str) -> tuple[str, Decimal | None]:
    """'QAR117.95', 'NPR 185,320', '3135 NPR', 'SAR  545' -> (currency, amount). No amount -> ('', None)."""
    t = (text or "").replace("\xa0", " ").upper()
    m = re.search(r"\b([A-Z]{3})\s*([\d,]+(?:\.\d+)?)", t) or re.search(r"([\d,]+(?:\.\d+)?)\s*([A-Z]{3})\b", t)
    if not m:
        return "", None
    cur, num = (m.group(1), m.group(2)) if m.group(1).isalpha() else (m.group(2), m.group(1))
    try:
        return cur, Decimal(num.replace(",", "")).quantize(CENT)
    except Exception:
        return "", None


def guess_outcome(status: str, credit_note: str) -> str:
    """What came of it, read from the credit note column as the team writes it."""
    t = (credit_note or "").lower()
    if "credit note received" in t or "credit note recieved" in t:
        return "CREDIT_RECEIVED"
    if "will be settled" in t:
        return "AGREED"
    if "rejected" in t and ("adjusted" in t or "settled" in t):
        return "PARTLY"
    if "settled" in t or "adjusted" in t:
        return "SETTLED"
    if "rejected" in t or "was used" in t or " used" in t or t.startswith("used") or "customer copy" in t:
        return "REJECTED"
    if "no response" in t or "no reply" in t:
        return "NO_RESPONSE"
    return "OPEN" if status == "PENDING" else "CLOSED"


def station_for(party: str) -> str:
    return PARTY_STATION.get(re.sub(r"\s+", " ", party.strip().upper()), "")


def _status(v: Any) -> str:
    return "DONE" if str(v or "").strip().lower() in ("done", "closed", "complete", "completed") else "PENDING"


def read_excel(data: bytes) -> tuple[list[dict], list[str]]:
    """The team's sheet: Date Raised, Discrepancy Raised to, Discrepancy, Action Taken, Status, Expected Credit Note Amt,
    Credit Note. Returns the rows and warnings; a total row ('Total in USD') is skipped."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception:
        raise RecordError("The file could not be read. Save it as .xlsx and try again.") from None
    for ws in wb.worksheets:
        head = None
        rows, warnings = [], []
        for r in ws.iter_rows():
            vals = [c.value for c in r]
            texts = [re.sub(r"\s+", " ", str(v)).strip().lower() if isinstance(v, str) else "" for v in vals]
            if head is None:
                if any(t.startswith("date raised") for t in texts) and any(t.startswith("discrepancy raised") for t in texts):
                    def col(prefix: str) -> int | None:
                        return next((i for i, t in enumerate(texts) if t.startswith(prefix)), None)
                    head = {"date": col("date raised"), "to": col("discrepancy raised"), "what": col("discrepancy"),
                            "action": col("action"), "status": col("status"), "expected": col("expected"), "credit": col("credit note")}
                    if head["what"] == head["to"]:
                        head["what"] = next((i for i, t in enumerate(texts) if t == "discrepancy"), None)
                continue
            get = lambda k: vals[head[k]] if head[k] is not None and head[k] < len(vals) else None  # noqa: E731
            d = get("date")
            if any(isinstance(v, str) and v.strip().lower().startswith("total") for v in vals) and not isinstance(d, (date, datetime)):
                continue
            if d is None and not get("what"):
                continue
            if isinstance(d, datetime):
                d = d.date()
            if isinstance(d, str):
                for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d-%b-%Y"):
                    try:
                        d = datetime.strptime(d.strip(), fmt).date()
                        break
                    except ValueError:
                        pass
            if not isinstance(d, date):
                warnings.append(f"Row {r[0].row}: '{get('date')}' is not a date: left out")
                continue
            party = re.sub(r"\s+", " ", str(get("to") or "")).strip()
            expected = re.sub(r"\s+", " ", str(get("expected") or "")).strip()
            credit = str(get("credit") or "").strip()
            status = _status(get("status"))
            cur, amt = money(expected)
            if amt is None and expected:
                warnings.append(f"Row {r[0].row} ({d:%d %b %Y}, {party}): no amount in '{expected}'")
            outcome = guess_outcome(status, credit)
            rec_cur, rec_amt = money(credit)
            recovered = None
            if outcome in RECOVERED:
                recovered = rec_amt if rec_amt is not None and (rec_cur == cur or not cur) else amt
            rows.append({"date_raised": d, "raised_to": party.upper() if len(party) <= 6 else party, "station_code": station_for(party),
                         "discrepancy": str(get("what") or "").strip(), "action_taken": str(get("action") or "").strip()[:300],
                         "status": status, "outcome": outcome, "currency": cur or rec_cur, "expected_amount": amt,
                         "expected_text": expected[:120], "recovered_amount": recovered, "credit_note": credit})
        if head is not None:
            if not rows:
                raise RecordError("The sheet has the headings but no rows with a date.")
            return rows, warnings
    raise RecordError("No 'Date Raised' and 'Discrepancy Raised to' headings were found.")


def rates(db: Session) -> dict[str, Decimal]:
    return {r.currency: Decimal(r.per_usd) for r in db.execute(select(FxRate)).scalars()}


def as_dict(r: DiscrepancyRecord) -> dict:
    return {"id": str(r.id), "date_raised": r.date_raised.isoformat(), "raised_to": r.raised_to, "station_code": r.station_code,
            "discrepancy": r.discrepancy, "action_taken": r.action_taken, "status": r.status, "outcome": r.outcome,
            "outcome_label": OUTCOMES.get(r.outcome, r.outcome), "currency": r.currency,
            "expected_amount": f"{r.expected_amount:.2f}" if r.expected_amount is not None else None,
            "expected_text": r.expected_text,
            "recovered_amount": f"{r.recovered_amount:.2f}" if r.recovered_amount is not None else None,
            "credit_note": r.credit_note, "updated_at": r.updated_at.isoformat(),
            "upload_id": str(r.upload_id) if r.upload_id else None, "mail_text": r.mail_text or ""}


def dashboard(db: Session, records: list[DiscrepancyRecord]) -> dict:
    fx = rates(db)
    missing: set[str] = set()

    def usd(cur: str, amt: Decimal | None) -> Decimal:
        if amt is None or not cur:
            return Decimal(0)
        if cur not in fx or not fx[cur]:
            missing.add(cur)
            return Decimal(0)
        return amt / fx[cur]

    def blank() -> dict:
        return {"count": 0, "raised_usd": Decimal(0), "recovered_usd": Decimal(0), "rejected_usd": Decimal(0), "open_usd": Decimal(0),
                "open": 0, "by_currency": defaultdict(Decimal)}

    years: dict[int, dict] = defaultdict(blank)
    parties: dict[str, dict] = defaultdict(blank)
    stations: dict[str, dict] = defaultdict(blank)
    total = blank()
    for r in records:
        raised = usd(r.currency, r.expected_amount)
        recovered = usd(r.currency, r.recovered_amount) if r.outcome in RECOVERED else Decimal(0)
        for b in (years[r.date_raised.year], parties[r.raised_to.upper()], stations[r.station_code or "—"], total):
            b["count"] += 1
            b["raised_usd"] += raised
            b["recovered_usd"] += recovered
            if r.outcome == "REJECTED":
                b["rejected_usd"] += raised
            if r.status == "PENDING" or r.outcome in ("OPEN", "NO_RESPONSE", "AGREED"):
                b["open"] += 1
                b["open_usd"] += raised
            if r.expected_amount is not None and r.currency:
                b["by_currency"][r.currency] += r.expected_amount

    def out(b: dict) -> dict:
        return {"count": b["count"], "raised_usd": f"{b['raised_usd'].quantize(CENT):f}",
                "recovered_usd": f"{b['recovered_usd'].quantize(CENT):f}", "rejected_usd": f"{b['rejected_usd'].quantize(CENT):f}",
                "open_usd": f"{b['open_usd'].quantize(CENT):f}", "open": b["open"],
                "recovery_rate": f"{(b['recovered_usd'] / b['raised_usd'] * 100).quantize(Decimal('0.1')):f}" if b["raised_usd"] else None,
                "by_currency": {k: f"{v.quantize(CENT):f}" for k, v in sorted(b["by_currency"].items())}}

    return {"total": out(total),
            "years": [{"year": y, **out(b)} for y, b in sorted(years.items())],
            "parties": sorted(({"party": p, **out(b)} for p, b in parties.items()), key=lambda x: -Decimal(x["raised_usd"])),
            "stations": sorted(({"station": s, **out(b)} for s, b in stations.items()), key=lambda x: -Decimal(x["raised_usd"])),
            "missing_rates": sorted(missing)}


def xlsx(records: list[DiscrepancyRecord], dash: dict, fx: dict[str, Decimal]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Discrepancy record"
    ws.append(HEADERS + ["Station", "Outcome", "Currency", "Expected amount", "Recovered amount"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A5F")
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for r in sorted(records, key=lambda x: x.date_raised):
        ws.append([r.date_raised, r.raised_to, r.discrepancy, r.action_taken, "Done" if r.status == "DONE" else "Pending",
                   r.expected_text or (f"{r.currency} {r.expected_amount}" if r.expected_amount is not None else ""), r.credit_note,
                   r.station_code, OUTCOMES.get(r.outcome, r.outcome), r.currency,
                   float(r.expected_amount) if r.expected_amount is not None else None,
                   float(r.recovered_amount) if r.recovered_amount is not None else None])
        ws.cell(ws.max_row, 1).number_format = "dd-mmm-yyyy"
        for col in (3, 7):
            ws.cell(ws.max_row, col).alignment = Alignment(wrap_text=True, vertical="top")
    ws.append([])
    ws.append(["", "", "", "Total in USD", "", f"USD {dash['total']['raised_usd']}"])
    ws.cell(ws.max_row, 4).font = Font(bold=True)
    ws.cell(ws.max_row, 6).font = Font(bold=True)
    for col, w in zip("ABCDEFGHIJKL", (13, 16, 60, 26, 10, 22, 45, 9, 26, 9, 15, 15)):
        ws.column_dimensions[col].width = w
    ys = wb.create_sheet("By year")
    ys.append(["Year", "Raised", "Raised (USD)", "Recovered (USD)", "Rejected (USD)", "Open", "Open (USD)", "Recovery %"])
    for c in ys[1]:
        c.font = Font(bold=True)
    for y in dash["years"] + [{"year": "Total", **dash["total"]}]:
        ys.append([y["year"], y["count"], float(y["raised_usd"]), float(y["recovered_usd"]), float(y["rejected_usd"]), y["open"],
                   float(y["open_usd"]), float(y["recovery_rate"]) if y["recovery_rate"] else None])
    for col in "CDEG":
        for cell in ys[col][1:]:
            cell.number_format = "#,##0.00"
    ys.append([])
    ys.append(["Exchange rates used (per 1 USD)"])
    for cur, v in sorted(fx.items()):
        ys.append([cur, float(v)])
    for col, w in zip("ABCDEFGH", (12, 9, 15, 16, 15, 7, 13, 11)):
        ys.column_dimensions[col].width = w
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
