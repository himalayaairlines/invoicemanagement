"""Dhaka: each CAAB document laid out as CAAB sends it (the embarkation bill, the P7/P8 bill, the OW and FATT
sheets), with H9's own figure under each of CAAB's and the difference.

H9's figures for a date come from the H9 DAC detail (total POB, and transit = outside SAARC; SAARC = POB - transit).
Where a date has no H9 detail they come from the flight log. Infants come from the flight log (the H9 sheet has none).
Amounts are H9's passengers at CAAB's own rates on the document, so a difference in amount is a difference in
passengers; a different rate is shown on its own.
"""
from __future__ import annotations

import calendar
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Station, TaxInvoice, TransitImport
from . import caab_invoices as ci

ZERO = Decimal(0)


def _m(v: Decimal) -> str:
    return f"{v.quantize(Decimal('0.01')):f}"


def h9_by_date(db: Session, station: Station, month: date, check: dict) -> dict[str, dict]:
    imports = {i.kind: i for i in db.execute(select(TransitImport).where(TransitImport.station_id == station.id,
                                                                         TransitImport.month == month)).scalars()}
    out: dict[str, dict] = {}
    if "POB" in imports:
        for r in imports["POB"].rows:
            d = out.setdefault(r["date"], {"flight": r.get("flight") or "H9679", "pob": 0, "outside": 0, "infant": 0, "source": "H9 detail"})
            d["pob"] += int(r["pob"])
    if "TRANSIT" in imports:
        for r in imports["TRANSIT"].rows:
            d = out.setdefault(r["date"], {"flight": "H9679", "pob": 0, "outside": 0, "infant": 0, "source": "H9 detail"})
            d["outside"] += sum(int(v) for v in r["sectors"].values())
    for f in check.get("flights", []):
        e = f["entered"]
        d = out.get(f["date"])
        if d is None:
            if e.get("pob") is None:
                continue
            out[f["date"]] = {"flight": f["flight"], "pob": e["pob"] or 0, "outside": e.get("transit") or 0,
                              "infant": e.get("infant") or 0, "source": "flight log"}
        else:
            d["infant"] += e.get("infant") or 0
            d["flight"] = f["flight"] or d["flight"]
    for d in out.values():
        d["saarc"] = max(0, d["pob"] - d["outside"])
    return dict(sorted(out.items()))


def _cell(caab, h9) -> dict:
    """One figure: CAAB's, H9's and the difference (CAAB - H9)."""
    diff = None
    if caab is not None and h9 is not None:
        diff = (Decimal(str(caab)) - Decimal(str(h9)))
        diff = int(diff) if diff == diff.to_integral() and not isinstance(caab, str) else _m(diff)
    return {"caab": caab, "h9": h9, "diff": diff}


def _num(v) -> Decimal:
    return Decimal(str(v)) if v is not None else ZERO


def view_emb(doc: TaxInvoice, h9: dict[str, dict]) -> dict:
    d = doc.details
    rate = Decimal(d["rate"])
    by_date = {f["date"]: f for f in d["flights"]}
    rows, tot = [], defaultdict(lambda: [ZERO, ZERO])
    for day in sorted(set(by_date) | set(h9)):
        c, h = by_date.get(day), h9.get(day)
        hv = {"pax": h["pob"], "infant": h["infant"], "transit": 0, "others": 0, "fee": h["pob"],
              "amount": _m(h["pob"] * rate)} if h else None
        row = {"date": day, "flight": (c or {}).get("flight") or (h or {}).get("flight", ""), "on_bill": c is not None, "in_h9": h is not None}
        for k in ("pax", "infant", "transit", "others", "fee", "amount"):
            row[k] = _cell(c[k] if c else None, hv[k] if hv else None)
            tot[k][0] += _num(c[k]) if c else ZERO
            tot[k][1] += _num(hv[k]) if hv else ZERO
        rows.append(row)
    total_amt_h9 = tot["amount"][1]
    summary = [
        {"label": "No. of passenger", **_cell(int(tot["pax"][0]), int(tot["pax"][1]))},
        {"label": "No. of fee-paying passenger", **_cell(int(tot["fee"][0]), int(tot["fee"][1]))},
        {"label": "No. of others / BG staff", **_cell(int(tot["others"][0]), 0)},
        {"label": "No. of infants", **_cell(int(tot["infant"][0]), int(tot["infant"][1]))},
        {"label": "No. of transits", **_cell(int(tot["transit"][0]), 0)},
        {"label": f"Amount (rate per passenger {d['rate']} BDT)", **_cell(_m(tot["amount"][0]), _m(total_amt_h9))},
        {"label": "VAT (15%)", **_cell(d["vat"], _m(total_amt_h9 * Decimal("0.15")))},
        {"label": "Total", **_cell(_m(tot["amount"][0] + Decimal(d["vat"])), _m(total_amt_h9 * Decimal("1.15")))},
    ]
    return {"kind": "EMB", "title": "Bill for embarkation", "currency": "BDT", "invoice_no": doc.invoice_no, "file_name": doc.file_name,
            "rate": d["rate"], "summary": summary, "bill": d.get("bill"),
            "columns": [["pax", "Total no of passenger"], ["infant", "Infant"], ["transit", "Transit"], ["others", "Others"],
                        ["fee", "No of fee-paying passenger"], ["amount", "Amount (BDT)"]],
            "rows": rows}


def view_p7p8(doc: TaxInvoice, h9: dict[str, dict]) -> dict:
    d = doc.details
    r = {k: {f: Decimal(v) for f, v in x.items()} for k, x in d["rates"].items()}
    by_date = {f["date"]: f for f in d["flights"]}
    keys = ("pax_saarc", "pax_outside", "infant_saarc", "infant_outside", "transit_saarc", "transit_outside",
            "others_saarc", "others_outside", "fee_saarc", "fee_outside", "amount")
    rows, tot = [], defaultdict(lambda: [ZERO, ZERO])
    for day in sorted(set(by_date) | set(h9)):
        c, h = by_date.get(day), h9.get(day)
        hv = None
        if h:
            fee_s, fee_o = h["saarc"] + h["infant"], h["outside"]
            amount = fee_s * (r["P7"]["saarc"] + r["P8"]["saarc"]) + fee_o * (r["P7"]["outside"] + r["P8"]["outside"])
            hv = {"pax_saarc": h["saarc"], "pax_outside": h["outside"], "infant_saarc": h["infant"], "infant_outside": 0,
                  "transit_saarc": 0, "transit_outside": 0, "others_saarc": 0, "others_outside": 0,
                  "fee_saarc": fee_s, "fee_outside": fee_o, "amount": _m(amount)}
        row = {"date": day, "flight": (c or {}).get("flight") or (h or {}).get("flight", ""), "on_bill": c is not None, "in_h9": h is not None}
        for k in keys:
            row[k] = _cell(c[k] if c else None, hv[k] if hv else None)
            tot[k][0] += _num(c[k]) if c else ZERO
            tot[k][1] += _num(hv[k]) if hv else ZERO
        rows.append(row)

    def pair(label: str, a: str, b: str) -> dict:
        return {"label": label, "saarc": _cell(int(tot[a][0]), int(tot[a][1])), "outside": _cell(int(tot[b][0]), int(tot[b][1]))}

    fees = []
    for key, name in (("P7", "(A) Airport development fee per passenger"), ("P8", "(B) Passenger security fee per passenger")):
        h9_amt = tot["fee_saarc"][1] * r[key]["saarc"] + tot["fee_outside"][1] * r[key]["outside"]
        fees.append({"label": name, "rate_saarc": f"{r[key]['saarc']:.2f}", "rate_outside": f"{r[key]['outside']:.2f}",
                     "amount": _cell(_m(r[key]["amount"]), _m(h9_amt)), "vat": _cell(_m(r[key]["vat"]), _m(h9_amt * Decimal("0.15")))})
    return {"kind": "P7P8", "title": "Bill for airport development fee & security fee", "currency": "USD", "invoice_no": doc.invoice_no,
            "file_name": doc.file_name, "bill": d.get("bill"),
            "summary_pairs": [pair("No. of passenger", "pax_saarc", "pax_outside"),
                              pair("No. of fee-paying passenger (airport development & passenger security)", "fee_saarc", "fee_outside"),
                              pair("No. of infants", "infant_saarc", "infant_outside"), pair("No. of transits", "transit_saarc", "transit_outside"),
                              pair("No. of others / BG staff", "others_saarc", "others_outside")],
            "fees": fees,
            "groups": [["pax", "Total no of passenger"], ["infant", "Infant"], ["transit", "Transit"], ["others", "Others"],
                       ["fee", "No of fee-paying passenger"]],
            "rows": rows}


def view_sheet(doc: TaxInvoice, h9: dict[str, dict], month: date) -> dict:
    d = doc.details
    kind = doc.kind
    days = calendar.monthrange(month.year, month.month)[1]
    by_day = {r["day"]: r for r in d["day_rows"]}
    rows, tot = [], defaultdict(lambda: [0, 0])
    for n in range(1, days + 1):
        iso = date(month.year, month.month, n).isoformat()
        c, h = by_day.get(n), h9.get(iso)
        hv = {"total": h["pob"], "transit": 0, "chd": h["infant"], "ar1": h["outside"], "ar2": h["saarc"], "ar3": 0, "pax": h["pob"]} if h else \
            {"total": 0, "transit": 0, "chd": 0, "ar1": 0, "ar2": 0, "ar3": 0, "pax": 0}
        fl = (c or {}).get("flight") or ""
        row = {"sl": n, "date": iso, "flight": fl if re.fullmatch(r"H9\d{3,4}", fl) else (h or {}).get("flight") or "H9679",
               "in_h9": h is not None, "check": (c or {}).get("check", "")}
        for k in ("total", "transit", "chd", "ar1", "ar2", "ar3", "pax"):
            cv = c[k] if c else 0
            row[k] = _cell(cv, hv[k])
            tot[k][0] += cv
            tot[k][1] += hv[k]
        rows.append(row)
    rates = list(d.get("rates") or []) + ci.DEFAULT_RATES[kind][len(d.get("rates") or []):]
    areas = []
    for i, (k, name) in enumerate((("ar1", "Area - 1 (outside SAARC)"), ("ar2", "Area - 2 (SAARC)"), ("ar3", "Area - 3"))):
        rate = Decimal(rates[i])
        areas.append({"label": name, "rate": f"{rate:.0f}", "pax": _cell(tot[k][0], tot[k][1]),
                      "amount": _cell(_m(tot[k][0] * rate), _m(tot[k][1] * rate))})
    grand = _cell(_m(sum((Decimal(a["amount"]["caab"]) for a in areas), ZERO)), _m(sum((Decimal(a["amount"]["h9"]) for a in areas), ZERO)))
    title = "Calculation of excise duty tax (OW tax)" if kind == "OW" else "Calculation of foreign air travel tax (FATT)"
    return {"kind": kind, "title": title, "currency": "BDT", "invoice_no": doc.invoice_no, "file_name": doc.file_name,
            "columns": [["total", "Total no of pax"], ["transit", "Trnst pax"], ["chd", "CHD 0-5Y"], ["ar1", "Ar-1"], ["ar2", "Ar-2"],
                        ["ar3", "Ar-3"], ["pax", "Total pax"]],
            "rows": rows, "total": {k: _cell(v[0], v[1]) for k, v in tot.items()}, "areas": areas, "grand_total": grand}


ORDER = {"EMB": 0, "P7P8": 1, "OW": 2, "FATT": 3}


def views(db: Session, station: Station, month: date, check: dict) -> list[dict]:
    docs = db.execute(select(TaxInvoice).where(TaxInvoice.station_id == station.id, TaxInvoice.month == month)).scalars().all()
    docs = [d for d in docs if d.kind in ORDER]
    if not docs:
        return []
    h9 = h9_by_date(db, station, month, check)
    out = []
    for doc in sorted(docs, key=lambda x: ORDER[x.kind]):
        try:
            v = view_emb(doc, h9) if doc.kind == "EMB" else view_p7p8(doc, h9) if doc.kind == "P7P8" else view_sheet(doc, h9, month)
        except (KeyError, TypeError, ValueError, ArithmeticError):
            continue
        v["h9_source"] = sorted({x["source"] for x in h9.values()})
        out.append(v)
    return out
