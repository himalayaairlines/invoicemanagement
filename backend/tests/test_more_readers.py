"""DACO, SGS (Dammam) and NAC (Kathmandu) invoices read in their own layouts."""
from decimal import Decimal
from pathlib import Path

from app.services import more_readers as mr
from app.services import station_summary as ss

DATA = Path(__file__).parent / "data"


def _items(read):
    return {i["description"]: (i["qty"], i["amount"]) for b in read["flights"] for i in b["items"]}


def test_daco_invoices():
    r = mr.read_daco((DATA / "daco_dmm_sep2026.pdf").read_bytes())
    assert r["warnings"] == []
    assert (r["period_from"], r["period_to"]) == ("2026-09-01", "2026-09-30")
    assert r["grand_total"]["total"] == "416056.60"
    assert len(r["invoices"]) == 8
    it = _items(r)
    assert it["Ground power unit"] == ("11", "3850.00")
    assert it["Passenger loading bridge"] == ("14", "7000.00")
    assert it["CUTE charge"] == ("2271", "4542.00")
    assert it["ABC departing pax, international"] == ("2270", "351850.00")
    assert it["Security service, departing pax"] == ("2270", "18160.00")
    assert it["Landing"] == ("15", "17220.00")
    assert it["Check-in counters, shared spaces"] == ("15", "1377.00")
    assert it["Baggage and handling charge"] == ("4036", "6457.60")
    assert "ABC arriving pax, international" not in it          # billed at 0
    for inv in r["invoices"]:
        assert inv["items_count"] == len(inv["rows"])
        assert sum(Decimal(x["total"].replace(",", "")) for x in inv["rows"]) == Decimal(inv["total"].replace(",", ""))
    lines = {n for n, _, _ in ss.FORMATS[("DMM", "AIRPORT")]["lines"]}
    assert set(it) <= lines


def test_sgs_invoices():
    r = mr.read_sgs((DATA / "sgs_dmm_oct2026.pdf").read_bytes())
    assert r["warnings"] == []
    assert r["invoice_no"] == "950137885/950137936/950137937"
    assert r["grand_total"] == {"amount": "51826.10", "vat": "183.00", "total": "52009.10"}
    it = _items(r)
    assert it["Basic ground handling"] == ("6", "36395.10")
    assert it["Excess baggage ticket (incl. VAT)"] == ("61", "1403.00")
    assert it["Stationery extra baggage tag"] == ("1846", "1846.00")
    assert it["Push back"] == ("6", "3000.00")
    assert set(it) <= {n for n, _, _ in ss.FORMATS[("DMM", "GROUND_HANDLING")]["lines"]}
    assert r["invoices"][0]["customer_ref"] == "EBT SALES OCT-2026"
    # no bank details kept
    assert "500687272058" not in repr(r)


def test_nac_scanned_invoices():
    r = mr.read_nac((DATA / "nac_ktm_15-31oct2026.pdf").read_bytes())
    assert r["invoice_no"] == "HO-00289/HO-00297"
    assert r["grand_total"] == {"amount": "139875.52", "vat": "18183.82", "total": "158059.34"}
    a, b = r["invoices"]
    assert (a["from"], a["to"], b["from"], b["to"]) == ("2026-10-15", "2026-10-21", "2026-10-15", "2026-10-31")
    assert a["sub_a"] == "72951.22" and b["sub_a"] == "82181.30"
    assert [x["amount"] for x in a["less"]] == ["7,040.00", "297.00"]
    first = {i["description"]: (i["qty"], i["amount"]) for i in r["flights"][0]["items"]}
    assert first[mr.NAC_BASIC] == ("32", "63063.00")           # 70,400 less 7,040 and 297
    assert first["Potable water"] == ("2", "180.00")
    assert first["Cargo normal"] == ("25187", "1511.22")
    # the two invoices both say 15 Oct onwards
    assert any("billed twice" in w for w in r["warnings"])
    assert not any("misread" in w for w in r["warnings"])
    assert "12000406330139" not in repr(r)


def test_nac_scan_read_again_with_ocr():
    """A scan whose text layer is out of order and missing words (1-14 Nov): its pages are read again with OCR."""
    r = mr.read_nac((DATA / "nac_ktm_1-14nov2026.pdf").read_bytes())
    assert r["invoice_no"] == "HO-00317/HO-00341"
    assert (r["period_from"], r["period_to"]) == ("2026-11-01", "2026-11-14")
    assert r["grand_total"] == {"amount": "111437.39", "vat": "14486.86", "total": "125924.25"}
    a, b = r["invoices"]
    assert a["ok"] and b["ok"]
    assert (a["from"], a["to"], b["from"], b["to"]) == ("2026-11-01", "2026-11-07", "2026-11-08", "2026-11-14")
    first = {i["description"]: (i["qty"], i["amount"]) for i in r["flights"][0]["items"]}
    assert first[mr.NAC_BASIC] == ("29", "57420.00")           # 63,800 less 6,380
    assert first["Cargo perishable"] == ("447", "31.29") and first["Trestle"] == ("28", "756.00")
    assert b["bill_date"] == "2026-11-15"                       # printed 15-Nov-20
    assert any("printed as 15-Nov-20" in w for w in r["warnings"])
    assert [x["no"] for x in r["letter"]["rows"]] == ["HO-00317", "HO-00341"]
    assert not any("billed twice" in w or "misread" in w for w in r["warnings"])
