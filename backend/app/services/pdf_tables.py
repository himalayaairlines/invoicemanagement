"""A report or invoice imported as PDF: its tables read into a workbook, so the same readers as for Excel apply.

Each page's tables are read (ruled tables first, else columns found from the text's alignment). A page whose text
names a month ("OCT 2026", "October 2026") starts a sheet of that name, as the months of the POB workbook are
sheets; a page without one continues the sheet before it, so a table running over several pages stays together.
Cells holding a number become numbers and cells holding a date (16-Sep-25, 16/09/2025, 16 SEP 2025, 2025-09-16 ...)
become dates. A scanned PDF has no text to read and is refused.
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime
from typing import Any

from openpyxl import Workbook

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
MONTH_HEAD = re.compile(r"\b(JAN|FEB|MAR|APR|MAY|JUNE?|JULY?|AUG|SEPT?|OCT|NOV|DEC)[A-Z]*[\s\-/]*((?:19|20)\d{2})\b")


class PdfError(ValueError):
    pass


def _date(s: str) -> date | None:
    t = s.strip().upper().replace(".", "/")
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        y, mo, d = (int(x) for x in m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[\s\-/]?([A-Z]{3})[A-Z]*[\s\-/,]*(\d{2}|\d{4})", t)
        if m:
            d, mon, y = int(m.group(1)), m.group(2), int(m.group(3))
            if mon not in MONTHS:
                return None
            mo = MONTHS.index(mon) + 1
        else:
            m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})", t)
            if not m:
                return None
            d, mo, y = (int(x) for x in m.groups())     # day first, as in Nepal and Bangladesh
    if y < 100:
        y += 2000
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _cell(v: Any) -> Any:
    if v is None:
        return None
    s = re.sub(r"\s+", " ", str(v)).strip()
    if not s:
        return None
    if re.fullmatch(r"-?[\d,]+(\.\d+)?", s) and re.search(r"\d", s):
        n = s.replace(",", "")
        return float(n) if "." in n else int(n)
    d = _date(s)
    return datetime(d.year, d.month, d.day) if d else s


def _month_title(text: str) -> str | None:
    m = MONTH_HEAD.search(text.upper())
    if not m:
        return None
    return f"{m.group(1)[:3]} {m.group(2)}"


def workbook_from_pdf(data: bytes) -> bytes:
    """An .xlsx workbook (as bytes) holding the PDF's tables."""
    try:
        import pdfplumber
    except ImportError:  # pragma: no cover
        raise PdfError("PDF import is not available on this system.") from None
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception:
        raise PdfError("The PDF could not be read.") from None
    wb = Workbook()
    wb.remove(wb.active)
    sheet = None
    any_text = False
    with pdf:
        for n, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            any_text = any_text or bool(text.strip())
            tables = [t for t in page.extract_tables() if t and len(t) > 1]
            if not tables:
                t = page.extract_table({"vertical_strategy": "text", "horizontal_strategy": "text"})
                tables = [t] if t and len(t) > 1 else []
            # The text above the first table: a title such as "INVOICE NO: ..." or the month.
            above = text
            if tables:
                first = page.find_tables()
                if first:
                    above = page.crop((0, 0, page.width, max(1, first[0].bbox[1]))).extract_text() or ""
            title = _month_title(above) or _month_title(text if not tables else "")
            if sheet is None or (title and title != sheet.title):
                name = title or f"Page {n}"
                sheet = wb[name] if name in wb.sheetnames else wb.create_sheet(name[:31])
                for line in above.splitlines():          # keep the heading lines (invoice number, "FROM DAC" ...)
                    if line.strip():
                        sheet.append([line.strip()])
            for t in tables:
                for row in t:
                    if any(c not in (None, "") for c in row):
                        sheet.append([_cell(c) for c in row])
    if not any_text:
        raise PdfError("This PDF is a scanned image, so its figures can't be read. Import the Excel file, "
                       "or a PDF saved from Excel or from the system that made the report.")
    if not wb.sheetnames:
        raise PdfError("No table was found in the PDF.")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
