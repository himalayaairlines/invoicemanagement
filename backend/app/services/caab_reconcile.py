"""Dhaka: the CAAB passenger reconciliation. One row per date of the month, with:

- the system's figures from the daily flight log (System POB, System Non-SAARC = transit, System SAARC = non-transit),
  which the station may change here for the reconciliation only (the flight log itself is not changed);
- H9's figures from the H9 DAC detail (H9 Non-SAARC = the transit total, H9 Total POB, H9 SAARC = POB - transit);
- CAAB's figures from its documents (CAAB Total Pax, Area 1 = Non-SAARC, Area 2 = SAARC, from the OW sheet, else the
  FATT sheet, else the P7/P8 bill, else the embarkation bill for the total), and the tax CAAB billed for the date.

  System Non-SAARC = H9 Non-SAARC = transit = CAAB Area 1
  System SAARC     = H9 SAARC     = non-transit = CAAB Area 2
  System POB       = H9 Total POB = CAAB Total Pax

The tax CAAB billed for a date is compared with the tax expected at the agreement rates (Rates and costs) on the
system's passengers: OW and FATT on Area 1 / Area 2, the embarkation fee (BD) on every passenger, and P7/P8 on SAARC
passengers and infants and on Non-SAARC passengers. CAAB bills the VAT (E5) on each bill's month total, so the VAT is
compared in the monthly summary only. Only the documents imported are compared; the others are pending.

Status of a date: Missing Record (in one source but not another), Discrepancy (a figure or the tax does not match),
Pending (H9's detail or CAAB's documents not imported yet) or Matched.
"""
from __future__ import annotations

import calendar
import io
import json
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CaabRecRow, Station, TaxInvoice, TransitImport, User
from . import caab_invoices as ci
from . import transit_check
from .tax_reconcile import _rates

ZERO = Decimal(0)
CENT = Decimal("0.01")
DOC_ORDER = ("OW", "FATT", "P7P8", "EMB")
DOC_NAME = {"OW": "OW sheet", "FATT": "FATT sheet", "P7P8": "ADS bill (P7/P8)", "EMB": "EMB bill (BD)", "HAND": "figures entered by hand"}
# Figures the station enters by hand for a date, used where H9's detail or CAAB's documents do not have it.
MANUAL_INTS = ("h9_pob", "h9_non_saarc", "caab_total", "caab_area1", "caab_area2")
MANUAL_BILLED = {"OW": "billed_ow", "FATT": "billed_fatt", "EMB": "billed_bd", "P7P8": "billed_p7p8"}
DOC_CURRENCY = {"OW": "BDT", "FATT": "BDT", "P7P8": "USD", "EMB": "BDT"}
# The taxes each document bills, at the agreement rates: (code for Non-SAARC, code for SAARC) or one code for all.
TAX_NAME = {"OW": "OW travel tax", "FATT": "FATT (foreign air travel tax)", "EMB": "BD embarkation fee",
            "EMB_VAT": "E5 VAT on BD", "P7P8": "P7 / P8 airport development & security fee", "P7P8_VAT": "E5 VAT on P7 / P8"}
STATUSES = ("Matched", "Discrepancy", "Pending", "Missing Record")


class RecError(ValueError):
    pass


def _m(v: Decimal) -> str:
    return f"{v.quantize(CENT):f}"


def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


# ------------------------------------------------------------------------------------------------------- the sources

def _system(check: dict) -> dict[str, dict]:
    """The flight log's DAC-KTM departures by date (two departures on one date are added together)."""
    out: dict[str, dict] = {}
    for f in check["flights"]:
        e = f["entered"]
        if e["pob"] is None:
            continue
        d = out.setdefault(f["date"], {"flights": [], "ids": [], "pob": 0, "non_saarc": 0, "saarc": 0, "infant": 0})
        d["flights"].append(f["flight"])
        d["ids"].append(f["flight_log_id"])
        d["pob"] += e["pob"]
        d["non_saarc"] += e["transit"] or 0
        d["saarc"] += e["saarc"] if e.get("saarc") is not None else max(0, e["pob"] - (e["transit"] or 0))
        d["infant"] += e.get("infant") or 0
    return out


def _h9(db: Session, station: Station, month: date) -> tuple[bool, dict[str, dict], str]:
    imports = {i.kind: i for i in db.execute(select(TransitImport).where(TransitImport.station_id == station.id,
                                                                         TransitImport.month == month)).scalars()}
    out: dict[str, dict] = {}
    if "POB" in imports:
        for r in imports["POB"].rows:
            d = out.setdefault(r["date"], {"flight": r.get("flight") or "", "pob": 0, "non_saarc": 0})
            d["pob"] += _int(r["pob"])
    if "TRANSIT" in imports:
        for r in imports["TRANSIT"].rows:
            d = out.setdefault(r["date"], {"flight": "", "pob": 0, "non_saarc": 0})
            d["non_saarc"] += sum(_int(v) for v in r["sectors"].values())
    for d in out.values():
        d["saarc"] = d["pob"] - d["non_saarc"]
    out = {k: v for k, v in out.items() if v["pob"] or v["non_saarc"]}
    info = imports.get("TRANSIT") or imports.get("POB")
    return bool(imports), out, info.file_name if info else ""


def _sheet_rates(doc: TaxInvoice) -> list[Decimal]:
    got = list(doc.details.get("rates") or [])
    return [Decimal(str(x)) for x in got + ci.DEFAULT_RATES[doc.kind][len(got):]]


def _caab(docs: dict[str, TaxInvoice], month: date) -> dict[str, dict[str, dict]]:
    """Each CAAB document's figures by date: total, area1, area2, area3, billed (in the document's currency)."""
    out: dict[str, dict[str, dict]] = {}
    for kind, doc in docs.items():
        d = doc.details or {}
        by: dict[str, dict] = {}
        if kind in ("OW", "FATT"):
            rates = _sheet_rates(doc)
            days = calendar.monthrange(month.year, month.month)[1]
            for r in d.get("day_rows") or []:
                n = _int(r.get("day"))
                if not 1 <= n <= days:
                    continue
                a1, a2, a3 = _int(r.get("ar1")), _int(r.get("ar2")), _int(r.get("ar3"))
                total = _int(r.get("pax")) or a1 + a2 + a3
                if not (total or a1 or a2 or a3):
                    continue
                x = by.setdefault(date(month.year, month.month, n).isoformat(),
                                  {"total": 0, "area1": 0, "area2": 0, "area3": 0, "billed": ZERO, "check": ""})
                x["total"] += total
                x["area1"] += a1
                x["area2"] += a2
                x["area3"] += a3
                x["billed"] += a1 * rates[0] + a2 * rates[1] + a3 * rates[2]
                x["check"] = r.get("check") or x["check"]
        elif kind == "P7P8":
            for f in d.get("flights") or []:
                x = by.setdefault(f["date"], {"total": 0, "area1": 0, "area2": 0, "area3": None, "billed": ZERO, "check": ""})
                x["area1"] += _int(f.get("pax_outside"))
                x["area2"] += _int(f.get("pax_saarc"))
                x["total"] = x["area1"] + x["area2"]
                x["billed"] += Decimal(str(f.get("amount") or 0))
        elif kind == "EMB":
            for f in d.get("flights") or []:
                x = by.setdefault(f["date"], {"total": 0, "area1": None, "area2": None, "area3": None, "billed": ZERO, "check": ""})
                x["total"] += _int(f.get("pax"))
                x["billed"] += Decimal(str(f.get("amount") or 0))
        out[kind] = by
    return out


def _expected(kind: str, pax: dict, rates: dict) -> tuple[Decimal | None, str]:
    """The tax a document should bill for a date's passengers at the agreement rates (None and why, when a rate is missing)."""
    need = {"OW": ("CAAB_OW_ASIA", "CAAB_OW"), "FATT": ("CAAB_FATT_AREA2", "CAAB_FATT"), "EMB": ("CAAB_BD",),
            "P7P8": ("CAAB_P7", "CAAB_P7_NS", "CAAB_P8", "CAAB_P8_NS")}[kind]
    missing = [c for c in need if c not in rates or len(rates[c]) != 2]
    if missing:
        return None, f"no agreement rate for {', '.join(missing)}"
    r = {c: rates[c][0] for c in need}
    non, saarc = pax["non_saarc"], pax["saarc"]
    if kind == "OW":
        return non * r["CAAB_OW_ASIA"] + saarc * r["CAAB_OW"], ""
    if kind == "FATT":
        return non * r["CAAB_FATT_AREA2"] + saarc * r["CAAB_FATT"], ""
    if kind == "EMB":
        return pax["pob"] * r["CAAB_BD"], ""
    return sum(_p7p8_parts(pax, r).values(), ZERO), ""


def _p7p8_parts(pax: dict, r: dict) -> dict[str, Decimal]:
    fee_saarc = pax["saarc"] + pax.get("infant", 0)      # CAAB charges infants P7 and P8 at the SAARC rates
    return {"P7": fee_saarc * r["CAAB_P7"] + pax["non_saarc"] * r["CAAB_P7_NS"],
            "P8": fee_saarc * r["CAAB_P8"] + pax["non_saarc"] * r["CAAB_P8_NS"]}


def _vat_pct(rates: dict, code: str) -> Decimal | None:
    v = rates.get(code)
    return v[0] if v and len(v) == 3 else None


# ---------------------------------------------------------------------------------------------- the reconciliation

def build(db: Session, station: Station, month: date, check: dict | None = None) -> dict:
    if check is None:
        check = transit_check.check(db, station, month)
    system = _system(check)
    h9_imported, h9, h9_file = _h9(db, station, month)
    docs = {d.kind: d for d in db.execute(select(TaxInvoice).where(TaxInvoice.station_id == station.id,
                                                                   TaxInvoice.month == month)).scalars() if d.kind in DOC_ORDER}
    docs = {k: docs[k] for k in DOC_ORDER if k in docs}
    caab = _caab(docs, month)
    saved = {r.day.isoformat(): r for r in db.execute(select(CaabRecRow).where(CaabRecRow.station_id == station.id,
                                                                               CaabRecRow.month == month)).scalars()}
    names = {u.id: u.full_name for u in db.execute(select(User).where(User.id.in_(
        {r.verified_by for r in saved.values() if r.verified_by} | {r.updated_by for r in saved.values()}))).scalars()} if saved else {}

    manual_days = {d for d, r in saved.items() if any(getattr(r, c) is not None for c in (*MANUAL_INTS, *MANUAL_BILLED.values()))}
    days = sorted(set(system) | set(h9) | {d for by in caab.values() for d in by} | manual_days)
    rate_cache: dict = {}
    rows = []
    for day in days:
        s, h, rec = system.get(day), h9.get(day), saved.get(day)
        typed = {"h9": False, "caab": False, "billed": []}
        if h is None and rec is not None and rec.h9_pob is not None:
            # H9's figures entered by hand (the H9 DAC detail has no row for the date).
            non = rec.h9_non_saarc or 0
            h = {"flight": "", "pob": rec.h9_pob, "non_saarc": non, "saarc": rec.h9_pob - non}
            typed["h9"] = True
        # The system's figures: the flight log's, with the station's changes for the reconciliation.
        sys_row = None
        if s:
            log = {"pob": s["pob"], "non_saarc": s["non_saarc"], "saarc": s["saarc"]}
            cur = dict(log)
            changed = []
            if rec is not None:
                for k, col in (("pob", "sys_pob"), ("non_saarc", "sys_non_saarc"), ("saarc", "sys_saarc")):
                    v = getattr(rec, col)
                    if v is not None and v != log[k]:
                        cur[k] = v
                        changed.append(k)
                if rec.sys_saarc is None and ("pob" in changed or "non_saarc" in changed):
                    cur["saarc"] = cur["pob"] - cur["non_saarc"]
                    if cur["saarc"] != log["saarc"]:
                        changed.append("saarc")
            sys_row = {**cur, "infant": s["infant"], "flight_log": log, "changed": changed}

        per_doc = {k: by.get(day) for k, by in caab.items()}
        if not any(per_doc.values()) and rec is not None and rec.caab_total is not None:
            # CAAB's figures entered by hand (no imported document has the date).
            per_doc["HAND"] = {"total": rec.caab_total, "area1": rec.caab_area1, "area2": rec.caab_area2, "area3": 0,
                               "billed": ZERO, "check": ""}
            typed["caab"] = True
        primary = next((k for k in (*DOC_ORDER, "HAND") if per_doc.get(k) and per_doc[k]["area1"] is not None), None) \
            or next((k for k in (*DOC_ORDER, "HAND") if per_doc.get(k)), None)
        c = per_doc[primary] if primary else None
        caab_row = None if c is None else {"total": c["total"], "area1": c["area1"], "area2": c["area2"], "source": DOC_NAME[primary]}
        name_of = lambda k: "CAAB (entered by hand)" if k == "HAND" else f"CAAB {DOC_NAME[k]}"

        diffs: list[str] = []
        missing: list[str] = []
        bad: set[str] = set()
        present = {"system": s is not None, "h9": h is not None, "caab": c is not None}
        # Missing records: in one source but not in another one that is available.
        if any(present.values()):
            if s is None:
                missing.append("Not in the flight log (no DAC-KTM departure entered)")
                bad |= {"sys_pob", "sys_non_saarc", "sys_saarc"}
            if h9_imported and h is None:
                missing.append("Not in the H9 DAC detail")
                bad |= {"h9_pob", "h9_non_saarc", "h9_saarc"}
            for k in docs:
                if per_doc.get(k) is None:
                    missing.append(f"Not on CAAB's {DOC_NAME[k]}")
                    bad.add("caab_total")
        flight = ", ".join(s["flights"]) if s else (h or {}).get("flight") or ""

        def cmp(label: str, a, b, a_name: str, b_name: str, cells: tuple[str, ...]):
            if a is not None and b is not None and a != b:
                diffs.append(f"{label}: {a_name} {a}, {b_name} {b} (difference {a - b:+d})")
                bad.update(cells)

        if sys_row:
            if sys_row["pob"] != sys_row["non_saarc"] + sys_row["saarc"]:
                diffs.append(f"System POB {sys_row['pob']} is not Non-SAARC {sys_row['non_saarc']} + SAARC {sys_row['saarc']}")
                bad.add("sys_pob")
        if sys_row and h:
            cmp("Total POB", h["pob"], sys_row["pob"], "H9", "system", ("h9_pob",))
            cmp("Non-SAARC", h["non_saarc"], sys_row["non_saarc"], "H9", "system", ("h9_non_saarc",))
            cmp("SAARC", h["saarc"], sys_row["saarc"], "H9", "system", ("h9_saarc",))
        # CAAB's figures against the system's (else H9's); H9's against the system's are compared above.
        ref, ref_name = (sys_row, "system") if sys_row else (h, "H9") if h else (None, "")
        for k, x in per_doc.items():
            if x is None:
                continue
            name = name_of(k)
            if k == primary and ref is not None:
                cmp("Total pax", x["total"], ref["pob"], name, ref_name, ("caab_total",))
                if x["area1"] is not None:
                    cmp("Area 1 (Non-SAARC)", x["area1"], ref["non_saarc"], name, ref_name, ("caab_area1",))
                    cmp("Area 2 (SAARC)", x["area2"], ref["saarc"], name, ref_name, ("caab_area2",))
            if k != primary:
                for f, label in (("total", "Total pax"), ("area1", "Area 1"), ("area2", "Area 2")):
                    if x[f] is not None and c[f] is not None and x[f] != c[f]:
                        diffs.append(f"CAAB's documents differ, {label}: {DOC_NAME[primary]} {c[f]}, {DOC_NAME[k]} {x[f]}")
                        bad.add({"total": "caab_total", "area1": "caab_area1", "area2": "caab_area2"}[f])
            if x.get("area3"):
                diffs.append(f"{name}: {x['area3']} passenger(s) billed in Area 3 (rest of the world)")
                bad.add("caab_total")
            if x.get("check"):
                diffs.append(f"{name}: the scan {x['check']}: check the line against the paper")

        # The tax: billed by CAAB against expected at the agreement rates, on the system's passengers (else H9's).
        basis = sys_row or ({**h, "infant": 0} if h else None)
        rates = _rates(db, station, date.fromisoformat(day), rate_cache)
        shown: dict[str, Decimal] = defaultdict(Decimal)        # all CAAB billed for the date
        billed: dict[str, Decimal] = defaultdict(Decimal)       # billed where the expected tax could be worked out
        expected: dict[str, Decimal] = defaultdict(Decimal)
        by_tax = {}
        tax_diffs: list[str] = []
        hand_billed = {k: getattr(rec, col) for k, col in MANUAL_BILLED.items()
                       if rec is not None and k not in docs and getattr(rec, col) is not None}
        typed["billed"] = [k for k in DOC_ORDER if k in hand_billed]
        for k in [k for k in DOC_ORDER if k in docs or k in hand_billed]:
            cur = DOC_CURRENCY[k]
            b = Decimal(hand_billed[k]) if k in hand_billed else per_doc[k]["billed"] if per_doc.get(k) else ZERO
            e, why = _expected(k, basis, rates) if basis else (ZERO, "")
            shown[cur] += b
            if e is None:
                tax_diffs.append(f"{TAX_NAME[k]}: {why} in Rates and costs: the expected tax could not be worked out")
                by_tax[k] = {"billed": _m(b), "expected": None, "variance": None, "currency": cur, "typed": k in hand_billed}
                continue
            billed[cur] += b
            expected[cur] += e
            by_tax[k] = {"billed": _m(b), "expected": _m(e), "variance": _m(b - e), "currency": cur, "typed": k in hand_billed}
            if k == "P7P8" and basis and e:
                by_tax[k]["parts"] = {x: _m(v) for x, v in _p7p8_parts(basis, {c: rates[c][0] for c in rates if len(rates[c]) == 2}).items()}
            if (b - e).copy_abs() >= CENT:
                tax_diffs.append(f"{TAX_NAME[k]}: billed {cur} {b:,.2f}, expected {cur} {e:,.2f} (variance {cur} {b - e:+,.2f})")
                bad.add("variance")
        variance = {cur: _m(billed[cur] - expected[cur]) for cur in expected}

        h9_ok = h9_imported or typed["h9"]
        caab_ok = bool(docs) or typed["caab"] or bool(typed["billed"])
        # passengers and tax are reported apart (the passenger reconciliation shows no amounts); the date's status counts both
        pax_status = "Missing Record" if missing else "Discrepancy" if diffs else "Pending" if not (h9_ok and caab_ok) else "Matched"
        tax_status = ("Pending" if not by_tax else "Discrepancy" if tax_diffs else "Matched")
        diffs = diffs + tax_diffs
        status = "Missing Record" if missing else "Discrepancy" if diffs else "Pending" if not (h9_ok and caab_ok) else "Matched"
        checks = {"h9": "completed" if h9_imported else "entered by hand" if typed["h9"] else "pending",
                  "caab": "completed" if len(docs) == len(DOC_ORDER) else "partly" if docs
                  else "entered by hand" if typed["caab"] or typed["billed"] else "pending",
                  "caab_docs": [DOC_NAME[k] for k in docs], "caab_pending": [DOC_NAME[k] for k in DOC_ORDER if k not in docs]}
        # Passenger variance: CAAB's figures less the system's (else H9's).
        pax_var = None
        if caab_row is not None and ref is not None:
            pax_var = {"total": caab_row["total"] - ref["pob"],
                       "non_saarc": None if caab_row["area1"] is None else caab_row["area1"] - ref["non_saarc"],
                       "saarc": None if caab_row["area2"] is None else caab_row["area2"] - ref["saarc"], "against": ref_name}
        row = {"date": day, "flight": flight, "flight_log_ids": s["ids"] if s else [], "pax_variance": pax_var,
               "system": sys_row, "h9": None if h is None else {"pob": h["pob"], "non_saarc": h["non_saarc"], "saarc": h["saarc"]},
               "caab": caab_row,
               "billed": {cur: _m(v) for cur, v in shown.items()} if by_tax else None,
               "expected": {cur: _m(v) for cur, v in expected.items()} if by_tax else None,
               "variance": variance if by_tax else None, "by_tax": by_tax, "typed": typed,
               "manual": {c: (None if rec is None or getattr(rec, c) is None else
                              (_m(getattr(rec, c)) if c.startswith("billed") else getattr(rec, c)))
                          for c in (*MANUAL_INTS, *MANUAL_BILLED.values())},
               "status": status, "pax_status": pax_status, "tax_status": tax_status, "tax_differences": tax_diffs,
               "missing": missing, "differences": diffs, "bad": sorted(bad), "checks": checks,
               "remarks": rec.remarks if rec else "", "verified": None, "verified_before": None}
        sig = _signature(row)
        if rec is not None and rec.verified_at is not None:
            who = {"by": names.get(rec.verified_by, ""), "at": rec.verified_at.isoformat()}
            if rec.verified_sig == sig:
                row["verified"] = who
            else:
                row["verified_before"] = who      # the figures changed after it was verified: verify it again
        row["signature"] = sig
        rows.append(row)

    return {"month": month.isoformat()[:7], "station": station.code, "rows": rows,
            "summary": _summary(db, station, month, rows, docs, rate_cache),
            "sources": {"h9": {"imported": h9_imported, "file_name": h9_file},
                        "caab": [{"kind": k, "name": DOC_NAME[k], "file_name": docs[k].file_name, "invoice_no": docs[k].invoice_no} for k in docs],
                        "caab_pending": [DOC_NAME[k] for k in DOC_ORDER if k not in docs],
                        "flight_log_days": len(system)},
            "counts": {st: sum(1 for r in rows if r["status"] == st) for st in STATUSES},
            "verified": sum(1 for r in rows if r["verified"])}


def _signature(row: dict) -> str:
    """The figures a verification vouches for."""
    s, h, c = row["system"] or {}, row["h9"] or {}, row["caab"] or {}
    return json.dumps([s.get("pob"), s.get("non_saarc"), s.get("saarc"), h.get("pob"), h.get("non_saarc"), h.get("saarc"),
                       c.get("total"), c.get("area1"), c.get("area2"), row["billed"], row["expected"]], separators=(",", ":"))[:400]


def _summary(db: Session, station: Station, month: date, rows: list[dict], docs: dict, rate_cache: dict) -> dict:
    def tot(part: str, key: str) -> int | None:
        vals = [r[part][key] for r in rows if r[part] and r[part].get(key) is not None]
        return sum(vals) if vals else None

    def var(key: str) -> int | None:
        vals = [r["pax_variance"][key] for r in rows if r["pax_variance"] and r["pax_variance"][key] is not None]
        return sum(vals) if vals else None

    pax = {"var_total": var("total"), "var_non_saarc": var("non_saarc"), "var_saarc": var("saarc"), "sys_pob": tot("system", "pob"), "sys_non_saarc": tot("system", "non_saarc"), "sys_saarc": tot("system", "saarc"),
           "caab_total": tot("caab", "total"), "h9_non_saarc": tot("h9", "non_saarc"), "h9_saarc": tot("h9", "saarc"),
           "h9_pob": tot("h9", "pob"), "caab_area1": tot("caab", "area1"), "caab_area2": tot("caab", "area2")}
    taxes = []
    for k in DOC_ORDER:
        cur = DOC_CURRENCY[k]
        if k not in docs and any(k in r["by_tax"] for r in rows):
            # Not imported: the amounts entered by hand on some dates (the VAT is not entered by hand).
            b = sum((Decimal(r["by_tax"][k]["billed"]) for r in rows if k in r["by_tax"]), ZERO)
            known = [r["by_tax"][k] for r in rows if k in r["by_tax"] and r["by_tax"][k]["expected"] is not None]
            e = sum((Decimal(x["expected"]) for x in known), ZERO)
            vb = sum((Decimal(x["billed"]) for x in known), ZERO)
            taxes.append({"tax": TAX_NAME[k], "currency": cur, "document": "entered by hand", "pending": False,
                          "billed": _m(b), "expected": _m(e), "variance": _m(vb - e)})
            if k in ("EMB", "P7P8"):
                taxes.append({"tax": TAX_NAME[f"{k}_VAT"], "currency": cur, "document": DOC_NAME[k], "pending": True,
                              "billed": None, "expected": None, "variance": None})
            continue
        if k not in docs:
            taxes.append({"tax": TAX_NAME[k], "currency": cur, "document": DOC_NAME[k], "pending": True,
                          "billed": None, "expected": None, "variance": None})
            if k in ("EMB", "P7P8"):
                taxes.append({"tax": TAX_NAME[f"{k}_VAT"], "currency": cur, "document": DOC_NAME[k], "pending": True,
                              "billed": None, "expected": None, "variance": None})
            continue
        b = sum((Decimal(r["by_tax"][k]["billed"]) for r in rows if k in r["by_tax"]), ZERO)
        if any(r["by_tax"][k]["expected"] is None for r in rows if k in r["by_tax"]):
            # A rate missing in Rates and costs: billed shown, nothing compared.
            taxes.append({"tax": TAX_NAME[k], "currency": cur, "document": DOC_NAME[k], "pending": False, "no_rate": True,
                          "billed": _m(b), "expected": None, "variance": None})
            if k in ("EMB", "P7P8"):
                vb = Decimal(str((docs[k].details or {}).get("vat") or 0)) if k == "EMB" else sum(
                    (Decimal(str(((docs[k].details or {}).get("rates") or {}).get(x, {}).get("vat") or 0)) for x in ("P7", "P8")), ZERO)
                taxes.append({"tax": TAX_NAME[f"{k}_VAT"], "currency": cur, "document": DOC_NAME[k], "pending": False, "no_rate": True,
                              "billed": _m(vb), "expected": None, "variance": None})
            continue
        e = sum((Decimal(r["by_tax"][k]["expected"]) for r in rows if k in r["by_tax"]), ZERO)
        taxes.append({"tax": TAX_NAME[k], "currency": cur, "document": DOC_NAME[k], "pending": False,
                      "billed": _m(b), "expected": _m(e), "variance": _m(b - e)})
        if k in ("EMB", "P7P8"):
            # CAAB bills the VAT on the bill's month total. Expected: the agreement's E5 percentage of the expected tax.
            d = docs[k].details or {}
            if k == "EMB":
                vb = Decimal(str(d.get("vat") or 0))
                pct = _vat_pct(_rates(db, station, month, rate_cache), "CAAB_E5_BD")
                ve = (e * pct / 100).quantize(CENT) if pct is not None else ZERO
            else:
                vb = sum((Decimal(str((d.get("rates") or {}).get(x, {}).get("vat") or 0)) for x in ("P7", "P8")), ZERO)
                r_m = _rates(db, station, month, rate_cache)
                ve = ZERO
                for x in ("P7", "P8"):
                    part = sum((Decimal(r["by_tax"][k].get("parts", {}).get(x, "0")) for r in rows if k in r["by_tax"]), ZERO)
                    p = _vat_pct(r_m, f"CAAB_E5_{x}")
                    ve += (part * p / 100).quantize(CENT) if p is not None else ZERO
            taxes.append({"tax": TAX_NAME[f"{k}_VAT"], "currency": cur, "document": DOC_NAME[k], "pending": False,
                          "billed": _m(vb), "expected": _m(ve), "variance": _m(vb - ve)})
    totals = {}
    for t in taxes:
        if t["pending"] or t.get("no_rate"):
            continue
        x = totals.setdefault(t["currency"], {"billed": ZERO, "expected": ZERO})
        x["billed"] += Decimal(t["billed"])
        x["expected"] += Decimal(t["expected"])
    return {"pax": pax, "taxes": taxes,
            "totals": {cur: {"billed": _m(v["billed"]), "expected": _m(v["expected"]), "variance": _m(v["billed"] - v["expected"])}
                       for cur, v in sorted(totals.items())}}


# --------------------------------------------------------------------------------------------- the station's changes

def update(db: Session, user: User, station: Station, month: date, day: date, body: dict) -> dict:
    """Change the system's figures for the reconciliation, the remarks, or verify / un-verify a date. Returns what
    changed, for the audit trail."""
    if (day.year, day.month) != (month.year, month.month):
        raise RecError(f"{day:%d %b %Y} is not in {month:%B %Y}.")
    current = {r["date"]: r for r in build(db, station, month)["rows"]}
    row = current.get(day.isoformat())
    if row is None and body.get("manual") is None:
        raise RecError(f"{day:%d %b %Y} is not in the reconciliation: enter its H9 or CAAB figures to add it.")
    row = row or {"system": None}
    rec = db.execute(select(CaabRecRow).where(CaabRecRow.station_id == station.id, CaabRecRow.day == day)).scalar_one_or_none()
    if rec is None:
        rec = CaabRecRow(station_id=station.id, month=month, day=day, updated_by=user.id)
        db.add(rec)
    changes: dict = {}
    if body.get("reset_system"):
        if any(getattr(rec, c) is not None for c in ("sys_pob", "sys_non_saarc", "sys_saarc")):
            changes["system"] = "back to the flight log's figures"
        rec.sys_pob = rec.sys_non_saarc = rec.sys_saarc = None
    elif body.get("system") is not None:
        if row["system"] is None:
            raise RecError("This date has no DAC-KTM departure in the flight log: enter the flight in the daily flight log.")
        log = row["system"]["flight_log"]
        new = body["system"]
        for k, col in (("pob", "sys_pob"), ("non_saarc", "sys_non_saarc"), ("saarc", "sys_saarc")):
            v = new.get(k)
            if v is None:
                continue
            if not isinstance(v, int) or v < 0 or v > 1000:
                raise RecError("Passenger figures must be whole numbers from 0 to 1000.")
            before = getattr(rec, col) if getattr(rec, col) is not None else row["system"][k]
            setattr(rec, col, None if v == log[k] else v)
            if before != v:
                changes[k] = {"from": before, "to": v, "flight_log": log[k]}
    if body.get("manual") is not None:
        new = body["manual"]
        for col in MANUAL_INTS:
            v = new.get(col)
            if v is not None and (not isinstance(v, int) or not 0 <= v <= 1000):
                raise RecError("Passenger figures must be whole numbers from 0 to 1000.")
        if new.get("h9_non_saarc") is not None and new.get("h9_pob") is None:
            raise RecError("Enter H9's Total POB with its Non-SAARC passengers.")
        if new.get("h9_pob") is not None and (new.get("h9_non_saarc") or 0) > new["h9_pob"]:
            raise RecError("H9's Non-SAARC passengers can't be more than its Total POB.")
        a1, a2, tot = new.get("caab_area1"), new.get("caab_area2"), new.get("caab_total")
        if (a1 is not None or a2 is not None) and tot is None:
            raise RecError("Enter CAAB's Total Pax with its Area 1 and Area 2.")
        if tot is not None and a1 is not None and a2 is not None and a1 + a2 != tot:
            raise RecError(f"CAAB's Area 1 {a1} + Area 2 {a2} is not its Total Pax {tot}.")
        for col in MANUAL_BILLED.values():
            v = new.get(col)
            if isinstance(v, str) and not v.strip():
                new[col] = v = None
            if v is not None:
                try:
                    v = Decimal(str(v).replace(",", "").strip()).quantize(CENT)
                except ArithmeticError:
                    raise RecError("Billed tax must be an amount, e.g. 158000.00.") from None
                if v < 0 or v > Decimal("100000000"):
                    raise RecError("Billed tax must be an amount from 0 to 100,000,000.")
                new[col] = v
        for col in (*MANUAL_INTS, *MANUAL_BILLED.values()):
            before, after = getattr(rec, col), new.get(col)
            if (before if before is None else str(before)) != (after if after is None else str(after)):
                changes[f"by hand {col}"] = {"from": None if before is None else str(before), "to": None if after is None else str(after)}
                setattr(rec, col, after)
    if "remarks" in body and body["remarks"] is not None:
        text = str(body["remarks"]).strip()[:500]
        if text != rec.remarks:
            changes["remarks"] = {"from": rec.remarks, "to": text}
            rec.remarks = text
    rec.updated_by = user.id
    rec.updated_at = datetime.now(timezone.utc)
    db.flush()
    if body.get("verify") is not None:
        # Verified against the figures as they now stand (after any change above).
        after = {r["date"]: r for r in build(db, station, month)["rows"]}[day.isoformat()]
        if body["verify"]:
            if after["status"] != "Matched" and not rec.remarks.strip():
                raise RecError(f"This date is {after['status']}: enter a remark saying why it is verified.")
            rec.verified_by, rec.verified_at, rec.verified_sig = user.id, datetime.now(timezone.utc), after["signature"]
            changes["verified"] = after["status"]
        elif rec.verified_at is not None:
            rec.verified_by, rec.verified_at, rec.verified_sig = None, None, ""
            changes["verified"] = "removed"
        db.flush()
    return changes


def verify_matched(db: Session, user: User, station: Station, month: date) -> int:
    """Verify every Matched date not yet verified."""
    n = 0
    for r in build(db, station, month)["rows"]:
        if r["status"] == "Matched" and not r["verified"]:
            day = date.fromisoformat(r["date"])
            rec = db.execute(select(CaabRecRow).where(CaabRecRow.station_id == station.id, CaabRecRow.day == day)).scalar_one_or_none()
            if rec is None:
                rec = CaabRecRow(station_id=station.id, month=month, day=day, updated_by=user.id)
                db.add(rec)
            rec.verified_by, rec.verified_at, rec.verified_sig = user.id, datetime.now(timezone.utc), r["signature"]
            rec.updated_by, rec.updated_at = user.id, datetime.now(timezone.utc)
            n += 1
    db.flush()
    return n


# -------------------------------------------------------------------------------------------------------- the Excel

HEADS = ["Date", "Flight", "System POB", "System Non-SAARC", "System SAARC", "H9 Non-SAARC", "H9 SAARC",
         "H9 Total POB", "CAAB Area 1", "CAAB Area 2", "CAAB Total Pax", "Pax Variance Total", "Pax Variance Non-SAARC",
         "Pax Variance SAARC", "Status", "Differences", "Remarks", "Verified by", "Verified at"]
CELL_KEYS = ["", "", "sys_pob", "sys_non_saarc", "sys_saarc", "h9_non_saarc", "h9_saarc", "h9_pob", "caab_area1",
             "caab_area2", "caab_total", "pv_total", "pv_non_saarc", "pv_saarc"]
STATUS_FILL = {"Matched": "D9EAD3", "Discrepancy": "F4CCCC", "Pending": "FFF2CC", "Missing Record": "F9CB9C"}


def xlsx(data: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "CAAB reconciliation"
    head_fill, red = PatternFill("solid", fgColor="1F3A5F"), PatternFill("solid", fgColor="F4CCCC")
    m = date.fromisoformat(data["month"] + "-01")
    ws.append([f"{data['station']} CAAB passenger invoice reconciliation, {m:%B %Y}"])
    ws["A1"].font = Font(bold=True, size=13)
    src = data["sources"]
    ws.append([f"Flight log: {src['flight_log_days']} date(s). H9 DAC detail: "
               + (src["h9"]["file_name"] or "imported" if src["h9"]["imported"] else "pending (not imported)")
               + ". CAAB: " + ("; ".join(f"{d['name']} {d['invoice_no']}".strip() for d in src["caab"]) or "no document imported")
               + (f". Pending: {', '.join(src['caab_pending'])}" if src["caab_pending"] else "")])
    ws.append([f"Matched {data['counts']['Matched']}, Discrepancy {data['counts']['Discrepancy']}, Pending {data['counts']['Pending']}, "
               f"Missing Record {data['counts']['Missing Record']}; verified {data['verified']} of {len(data['rows'])}"])
    ws.append([])
    ws.append(HEADS)
    hr = ws.max_row
    for c in ws[hr]:
        c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), head_fill, Alignment(wrap_text=True, vertical="top")
    num = lambda v: None if v is None else float(v)
    for r in data["rows"]:
        s, h, c = r["system"] or {}, r["h9"] or {}, r["caab"] or {}
        pv = r["pax_variance"] or {}
        ws.append([date.fromisoformat(r["date"]), r["flight"], s.get("pob"), s.get("non_saarc"), s.get("saarc"),
                   h.get("non_saarc"), h.get("saarc"), h.get("pob"), c.get("area1"), c.get("area2"), c.get("total"),
                   pv.get("total"), pv.get("non_saarc"), pv.get("saarc"), r["status"],
                   "\n".join(r["missing"] + r["differences"]), r["remarks"],
                   (r["verified"] or {}).get("by", ""), (r["verified"] or {}).get("at", "")[:16].replace("T", " ")])
        row = ws[ws.max_row]
        row[0].number_format = "dd-mmm-yyyy"
        for i, k in enumerate(CELL_KEYS):
            if k.startswith("pv_") and row[i].value:
                row[i].fill = red
            elif k and k in r["bad"]:
                row[i].fill = red
        row[14].fill = PatternFill("solid", fgColor=STATUS_FILL[r["status"]])
        row[15].alignment = Alignment(wrap_text=True, vertical="top")
        row[16].alignment = Alignment(wrap_text=True, vertical="top")
    # The month's totals under the table.
    p = data["summary"]["pax"]
    totals = data["summary"]["totals"]
    ws.append(["Monthly total", "", p["sys_pob"], p["sys_non_saarc"], p["sys_saarc"], p["h9_non_saarc"], p["h9_saarc"],
               p["h9_pob"], p["caab_area1"], p["caab_area2"], p["caab_total"], p["var_total"], p["var_non_saarc"], p["var_saarc"]])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    ws.append([])
    ws.append(["Monthly summary by tax", "", "", "Document", "", "Currency", "Billed tax", "Expected tax", "Amount variance"])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    for t in data["summary"]["taxes"]:
        ws.append([t["tax"], "", "", t["document"], "", t["currency"],
                   "Pending" if t["pending"] else num(t["billed"]), None if t["pending"] else num(t["expected"]),
                   None if t["pending"] else num(t["variance"])])
        for c in ws[ws.max_row][6:9]:
            c.number_format = "#,##0.00"
    for cur, t in totals.items():
        ws.append([f"Total {cur} compared (with VAT)", "", "", "", "", cur, num(t["billed"]), num(t["expected"]), num(t["variance"])])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        for c in ws[ws.max_row][6:9]:
            c.number_format = "#,##0.00"
    ws.append([])
    ws.append(["Expected tax: the agreement rates on the system's passengers. OW and FATT on Area 1 (Non-SAARC) and Area 2 (SAARC); "
               "BD on every passenger; P7/P8 on SAARC passengers and infants and on Non-SAARC passengers. VAT on each bill's month total."])
    for i, w in enumerate([12, 14, 9, 10, 9, 10, 9, 9, 9, 9, 9, 10, 10, 10, 15, 60, 40, 20, 17], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(row=hr + 1, column=3)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
