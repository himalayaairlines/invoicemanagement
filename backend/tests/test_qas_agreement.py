"""The Doha QAS amendment (QTR-CNT-2024-2130) loads exactly as transcribed, as drafts."""
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.agreements import qas_doh
from app.models import Contract, RateVersion, ServiceType


def test_transcription_is_internally_consistent():
    assert len(qas_doh.BASIC) == 5 and len(qas_doh.ADDITIONAL) == 64          # 30 rows on page 2, 34 on page 3
    codes = [r[0] for r in qas_doh.BASIC] + [r[0] for r in qas_doh.ADDITIONAL]
    assert len(set(codes)) == 69 and all(len(c) <= 24 for c in codes)
    assert [r[0] for r in qas_doh.ADDITIONAL if r[5] == qas_doh.TBI] == [
        "STN_MGMT", "LAND_VIP", "LAND_COACH", "HOTEL_PAX", "CREW_HOTEL", "CREW_TRANSPORT"]
    # The four amounts that were distorted in the scan are confirmed by QAS's rate sheet.
    assert not [r[0] for r in qas_doh.ADDITIONAL if r[6].get("unclear")]
    amounts = {r[0]: r[5] for r in qas_doh.ADDITIONAL}
    assert [amounts[c] for c in ("OFP_150", "ATC_FPL", "FHL_UPDATE", "LEAD_AGENT")] == ["116.00", "37.00", "51.00", "422.00"]
    # The rate sheet's two later periods reproduce QAS's invoice: rate held as invoiced, exact figure kept.
    fixed = qas_doh._fixed_rates()
    invoice = {"TURN_A320": "13868", "ACU_NB": "657", "AMBULIFT": "528", "CREW_BUS": "120", "CREW_COORD": "393", "DCS": "5.4",
               "GPU_28V_NB": "657", "PAX_BUS": "120", "WASTE_NB": "52", "LAVATORY": "459", "UMNR": "103", "WATER": "459", "PRM_WCHR": "103"}
    assert [c for c, _ in qas_doh.PRESELECTED] == list(invoice)
    for code, rate in invoice.items():
        assert qas_doh.later_versions(code, fixed[code])[-1][2] == Decimal(rate), code
    assert qas_doh.later_versions("TURN_A320", fixed["TURN_A320"])[-1][3] == "13867.65632"
    assert [(str(a), str(r)) for a, _b, r, _e in qas_doh.later_versions("VIP_LOUNGE", "226")] == [("2025-04-01", "226.00"), ("2026-04-26", "229.41")]


def test_load_creates_drafts_with_the_documents_values(world, db):
    station = world.new_station("Asia/Qatar")
    contract, clear, unclear = qas_doh.load(db, station, world.admin)
    db.commit()
    try:
        c = db.get(Contract, contract.id)
        assert (c.reference, c.currency, c.valid_from, c.valid_to) == ("QTR-CNT-2024-2130", "QAR", date(2024, 4, 1), date(2027, 3, 31))
        assert c.payment_terms_days == 30 and c.escalation_min_pct == Decimal("2.50")
        rates = db.execute(select(RateVersion).where(RateVersion.contract_id == c.id)).scalars().all()
        assert len(rates) == 198 and {r.status for r in rates} == {"DRAFT"} and not unclear and c.invoice_kind == "GROUND_HANDLING"

        def on(code, day):
            return next(r for r in rates if r.service_code == code and r.effective_from <= day <= (r.effective_to or date.max))
        # Paragraph 1.2: dated basic rates
        assert on("TURN_A320", date(2024, 7, 31)).unit_rate == Decimal("12556")
        assert on("TURN_A320", date(2024, 8, 1)).unit_rate == Decimal("13184")
        assert on("CARGO_IMPEXP", date(2024, 5, 1)).unit_rate == Decimal("0.23") and on("CARGO_IMPEXP", date(2025, 1, 1)).unit_rate == Decimal("0.25")
        assert on("CARGO_TRANSIT", date(2024, 5, 1)).unit_rate == Decimal("0.11") and on("CARGO_TRANSIT", date(2025, 1, 1)).unit_rate == Decimal("0.12")
        assert on("ULD_PLASTIC", date(2025, 3, 31)).unit_rate == Decimal("72") and on("ULD_SHRINK", date(2024, 4, 1)).unit_rate == Decimal("31")
        assert db.get(ServiceType, "TURN_A320").aircraft_types == "A319,A320"
        # Paragraph 2.1: a sample across both pages
        expected = {"SUPERVISOR": "128", "UMNR": "98", "INAD_PAX": "132", "AMBULIFT": "502", "VIP_LOUNGE": "226", "MEAL_VOUCHER": "39",
                    "BAG_STORAGE": "36.40", "CHECKIN_ADDL": "234", "HANDBAG_FEE": "313", "BAG_DLV_10": "56", "BAG_DLV_30P": "169",
                    "GPU_28V_NB": "625", "GPU_115V_WB": "738", "ACU_WB": "851", "SAFEGUARD": "780", "TOW_NB": "340", "TOW_WB": "510",
                    "PPE_NB": "269", "PPE_WB": "456", "DISINF_NB": "862", "DISINF_WB": "1866", "LAVATORY": "436", "WATER": "436",
                    "OFP_50": "99", "OFP_150P": "140", "LEAD_AGENT_HR": "106", "CUTE": "5.60", "DCS": "5.10", "MANPOWER_SK": "97",
                    "MANPOWER_UNSK": "76", "BAG_RECON": "374", "LMC_OFFLOAD": "502", "BP_RECON": "313"}
        for code, amount in expected.items():
            assert on(code, date(2024, 12, 1)).unit_rate == Decimal(amount), code
        # Fixed to 31 March 2025, then the rate sheet's two periods, to 31 March 2027.
        assert {r.effective_to for r in rates if not r.on_quotation} == {
            date(2024, 7, 31), date(2025, 3, 31), date(2026, 3, 31), date(2026, 4, 25), date(2027, 3, 31)}
        assert on("TURN_A320", date(2025, 6, 1)).unit_rate == Decimal("13514") and on("TURN_A320", date(2026, 11, 1)).unit_rate == Decimal("13868")
        assert on("DCS", date(2026, 11, 1)).unit_rate == Decimal("5.4") and on("CARGO_IMPEXP", date(2026, 11, 1)).unit_rate == Decimal("0.263")
        assert on("GPU_28V_NB", date(2026, 11, 1)).min_quantity == 1 and on("MANPOWER_SK", date(2026, 11, 1)).round_up is True
        # The invoice's 13 lines are on every new Doha flight, in the invoice's order.
        pre = sorted((s for s in db.execute(select(ServiceType).where(ServiceType.preselected.is_(True))).scalars()
                      if s.category == qas_doh.MOST_USED), key=lambda s: s.sort_order)
        assert [s.code for s in pre] == [c for c, _ in qas_doh.PRESELECTED]
        assert all(r.effective_to == date(2027, 3, 31) and r.unit_rate == 0 for r in rates if r.on_quotation)
        # Charging rules
        gpu, sup, man = on("GPU_28V_NB", date(2025, 1, 1)), on("SUPERVISOR", date(2025, 1, 1)), on("MANPOWER_SK", date(2025, 1, 1))
        assert gpu.min_quantity == 1 and man.round_up is True and sup.min_quantity == 4
        assert on("ATC_FPL", date(2025, 1, 1)).unit_rate == 37
    finally:
        for r in db.execute(select(RateVersion).where(RateVersion.contract_id == contract.id)).scalars():
            db.delete(r)
        db.delete(db.get(Contract, contract.id))
        db.commit()
