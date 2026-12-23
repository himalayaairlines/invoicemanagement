"""Dubai (DXB): dnata, Annex B1.0 to the IATA SGHA of January 2018 (signed 7 Jan 2025), 15 December 2024 to
30 November 2027, and dnata's price list for DXB and DWC, passenger and combi aircraft, valid from 1 October 2022
(the price list Annex B Paragraph 2.1 refers to for every service not in Paragraph 1). dnata bills the ground
handling invoice. All amounts in AED.

How each clause is held:
- 1.2 Handling charges per turnround: one service per aircraft type, with a rate for each of the three
  contract years (A320 7,813 / 8,163 / 8,408; A319 7,319 / 7,646 / 7,876). The flight date picks the rate.
- 1.5 and 1.7 technical landing, tail swap or return to ramp with a change of load: 50% of the turnround.
- 1.10 unscheduled offloading: 100%; 1.11 short-notice cancellation: 30% / 40% / 50%.
- 1.13 late arrival: 10% / 30% / 40% / 50% by length of delay; 1.14 grounded an hour or more longer than
  scheduled: 15% per hour, capped at 3 hours (enter the hours, at most 3).
- 1.15 ferry-leg rebates (25% / 50%): not automatic; type the amount on the turnround line.
- Appendix 3 economic surcharge (1% to 10% by UAE fuel price): held per flight as dnata bills it, A319 AED 305.84 and
  A320 AED 326.52 from November 2026 (4% of the turnround); when dnata changes it, enter the new rate.
- Price list: "equipment/labour hourly chargeable unit is 30 minutes or part thereof with a minimum charge of
  one hour" (held with a one-hour minimum); equipment on standby and not used is charged 50% (type the amount).
- Items "by separate agreement" are on quotation. One-time fees (APP, API, IET link and so on) are services too.
- Not charges to the airline, so not held: the 10% commission on ancillary and excess baggage sales.
- Taxes: none at present (Annex B 16.8); none is set.

The payment details in the agreement are not stored. Loaded as DRAFT rates for a second person to approve.
"""
from datetime import date

from sqlalchemy.orm import Session

from . import _table

CONTRACT_REF = "DNATA-H9-SGHA-B1.0-2024"
VENDOR = ("DNATA", "dnata")
CURRENCY = "AED"
START = date(2024, 12, 15)
END = date(2027, 11, 30)
PAYMENT_TERMS_DAYS = 30
INVOICE_KIND = "GROUND_HANDLING"
STATION_HINT = "DXB"
SOURCE = "dnata Annex B1.0 / price list Oct 2022"
NOTES = ("Annex B1.0 (SGHA Jan 2018), DXB, 15 Dec 2024 to 30 Nov 2027. Monthly invoice, payable in AED within 30 days; 1% a "
         "month on overdue amounts; disputes within 15 days of the invoice. Additional services at the price list valid from "
         "1 Oct 2022. Economic surcharge 1-10% on basic handling by UAE fuel price (Appendix 3). Ferry rebate 25% (ferry-in) / "
         "50% (ferry-out). Disbursements at cost + 10%. Standby equipment not used: 50%.")

TURN = "Ground handling invoice (dnata)"
SURCHARGE = "Surcharges on handling (dnata)"
MGMT = "Management functions"
PRM = "PRM handling"
CHECKIN = "Check-in and boarding"
OTHERS = "Passenger services, others"
MARHABA = "marhaba assistance"
BAGGAGE = "Baggage handling"
GSE = "Ground support equipment"
MOVING = "Moving of aircraft"
APPEARANCE = "Aircraft appearance"
ANCILLARY = "Ancillary services"
LOAD = "Load control and flight operations"
SUPPORT = "Support services"
SECURITY = "Security"
TECH = "Technical assistance"
DELIVERY = "Delayed baggage delivery"
SYSTEMS = "Systems and messages"

Y1, Y2, Y3 = (date(2024, 12, 15), date(2025, 11, 30)), (date(2025, 12, 1), date(2026, 11, 30)), (date(2026, 12, 1), END)
TURNS = "DN_TURN_A320,DN_TURN_A319"
ECON_FROM = date(2026, 11, 1)
HOUR = "per hour or part thereof"
PL = "price list"


def r(amount):
    return [(amount, None, END, None, None)]


def years(a, b, c):
    return [(a, Y1[0], Y1[1], None, None), (b, Y2[0], Y2[1], None, None), (c, Y3[0], Y3[1], None, None)]


def pct(p):
    return {"percent": (p, TURNS)}


SERVICES = [
    # Annex B Paragraph 1: handling charges per turnround and what is worked out from them
    ("DN_TURN_A320", "B 1.2", "Handling charge per turnround A320 (180Y)", "per turnround", TURN, None, years("7813", "8163", "8408"), {}),
    ("DN_TURN_A319", "B 1.2", "Handling charge per turnround A319 (144Y)", "per turnround", TURN, None, years("7319", "7646", "7876"), {}),
    # Appendix 3 economic surcharge, as dnata bills it per flight (from November 2026; change the rate when dnata does)
    ("DN_ECON_A319", "B App. 3", "Economic surcharge A319", "per flight", SURCHARGE, None, [("305.84", ECON_FROM, END, None, None)], {}),
    ("DN_ECON_A320", "B App. 3", "Economic surcharge A320", "per flight", SURCHARGE, None, [("326.52", ECON_FROM, END, None, None)], {}),
    ("DN_TECH_LANDING", "B 1.5, 1.7", "Technical landing, tail swap or return to ramp with change of load (50%)", "per landing", SURCHARGE, None, [], pct("50")),
    ("DN_OFFLOAD", "B 1.10", "Unscheduled offloading of loaded passengers, cargo, baggage or mail (100%)", "per flight", SURCHARGE, None, [], pct("100")),
    ("DN_CANCEL_96H", "B 1.11", "Cancellation notified 96 to 12 hours before STA (30%)", "per cancelled flight", SURCHARGE, None, [], pct("30")),
    ("DN_CANCEL_12H", "B 1.11", "Cancellation notified 12 to 6 hours before STA (40%)", "per cancelled flight", SURCHARGE, None, [], pct("40")),
    ("DN_CANCEL_6H", "B 1.11", "Cancellation notified 6 hours or less before STA (50%)", "per cancelled flight", SURCHARGE, None, [], pct("50")),
    ("DN_LATE_16", "B 1.13", "Late arrival 16 to 59 minutes after STA (10%)", "per flight", SURCHARGE, None, [], pct("10")),
    ("DN_LATE_60", "B 1.13", "Late arrival 60 to 120 minutes after STA (30%)", "per flight", SURCHARGE, None, [], pct("30")),
    ("DN_LATE_121", "B 1.13", "Late arrival 121 to 240 minutes after STA (40%)", "per flight", SURCHARGE, None, [], pct("40")),
    ("DN_LATE_241", "B 1.13", "Late arrival 241 minutes or more after STA (50%)", "per flight", SURCHARGE, None, [], pct("50")),
    ("DN_GROUNDED", "B 1.14", "Aircraft grounded longer than scheduled (15% per hour, capped at 3 hours)", "per hour (at most 3)", SURCHARGE, None, [], pct("15")),
    # Annex B Paragraph 2: additional charges
    ("DN_OWN_DCS", "B 2.2.1", "Carrier's own DCS, system charge", "per flight", SYSTEMS, None, r("325"), {}),
    ("DN_OWN_DCS_PAX", "B 2.2.1", "Carrier's own DCS, passenger checked in", "per passenger", SYSTEMS, None, r("0.85"), {}),
    ("DN_APP_SETUP", "B 2.2.2", "UAE APP set-up", "one-time", SYSTEMS, None, r("4970"), {}),
    ("DN_API_SETUP", "B 2.2.3", "UAE API PAXLST set-up", "one-time", SYSTEMS, None, r("2253"), {}),
    ("DN_DEST_API_SETUP", "B 2.2.4", "Destination API (UN-EDIFACT) set-up", "one-time", SYSTEMS, None, r("11970"), {}),
    ("DN_PRL_SETUP", "B 2.2.5", "PRL (passenger reconciliation list) set-up", "one-time", SYSTEMS, None, r("3665"), {}),
    ("DN_IET_SETUP", "B 2.2.6", "IET GHA link implementation", "one-time", SYSTEMS, None, r("42000"), {}),
    ("DN_IET_PAX", "B 2.2.6", "IET e-ticket passenger checked in", "per passenger", SYSTEMS, None, r("0.40"), {}),
    ("DN_IATCI_SETUP", "B 2.2.7", "IATCI link commissioning (USD 8,000)", "one-time", SYSTEMS, None, r(None), {"note": "USD 8,000"}),
    ("DN_IATCI_ANNUAL", "B 2.2.7", "IATCI maintenance and support (USD 3,000 a year)", "per year", SYSTEMS, None, r(None), {"note": "USD 3,000"}),
    ("DN_IATCI_PAX", "B 2.2.7", "IATCI through check-in passenger", "per passenger", SYSTEMS, None, r("0.40"), {}),
    ("DN_BRS", "B 2.3", "BRS use, outbound and transfer baggage", "per bag", SYSTEMS, None, r("0.27"), {}),
    ("DN_MESSAGE_MISSING", "B 2.4", "Message not received as required", "per message", SYSTEMS, None, r("80"), {}),
    ("DN_LOST_FOUND", "B 2.5", "Lost and found file above 30 per 1,000 inbound passengers", "per file", SYSTEMS, None, r("80"), {}),
    ("DN_WORLDTRACER", "B 1.2", "WorldTracer, use of dnata 2-letter code (non-member)", "per file", SYSTEMS, None, r("60"), {}),
    ("DN_AUDIT", "B 7.2", "Audit by the carrier (certified areas)", "per day or part", SYSTEMS, None, r("7200"), {}),
    ("DN_DISBURSEMENT", "B 3.1", "Disbursement on the carrier's behalf (cost + 10%)", "at cost", SYSTEMS, None, r(None), {}),
    # Price list: management functions
    ("DN_SUPERVISION", PL, "Supervision and/or co-ordination", "by separate charge", MGMT, None, r(None), {}),
    ("DN_STATION_MGMT", PL, "Station management", "by separate charge", MGMT, None, r(None), {}),
    ("DN_FLT_SUP_CKIN", PL, "Dedicated flight supervisor at check-in", "per flight (up to 3 hours)", MGMT, None, r("605"), {}),
    ("DN_FLT_SUP_WINGS", PL, "Dedicated flight supervisor above the wings (check-in and gate)", "per flight (up to 4 hours)", MGMT, None, r("807"), {}),
    # PRM handling
    ("DN_WCHR_PSM", PL, "PRM wheelchair assistance based on PSM/PNL", "per passenger", PRM, None, r("166"), {}),
    ("DN_WCHR_NO_PSM", PL, "PRM wheelchair service without PSM/PNL", "per passenger", PRM, None, r("245"), {}),
    ("DN_WCHR_NO_SHOW", PL, "PRM wheelchair no show against PSM/PNL", "per passenger", PRM, None, r("166"), {}),
    ("DN_BLIND_DEAF_PSM", PL, "Special PRM, blind and deaf, based on PSM/PNL", "per passenger", PRM, None, r("253"), {}),
    ("DN_BLIND_DEAF_NO", PL, "Special PRM, blind and deaf, without PSM/PNL", "per passenger", PRM, None, r("332"), {}),
    ("DN_AMBULIFT", PL, "PRM use of ambulift for stretcher transportation", "per service", PRM, None, r("436"), {}),
    ("DN_UMNR", PL, "Unaccompanied minor assistance based on PSM/PNL", "per service (up to 4 UM)", PRM, None, r("184"), {}),
    # Check-in and boarding
    ("DN_CHECKIN_ADDL", PL, "Additional check-in counter (subject to availability)", "per counter per hour", CHECKIN, None, r("166"), {}),
    ("DN_CARPET_STORE", PL, "Storage, positioning and removal of carpet, pylons, banner, weight scale", "per service", CHECKIN, None, r("140"), {}),
    ("DN_CARPET_POSITION", PL, "Positioning and removal only of carpet, pylons, banner, weight scale", "per service", CHECKIN, None, r("99"), {}),
    ("DN_PNL_100", PL, "Manual feeding of PNL/editing, aircraft up to 100 seats", "per flight", CHECKIN, None, r("323"), {}),
    ("DN_PNL_200", PL, "Manual feeding of PNL/editing, aircraft of 101 to 200 seats", "per flight", CHECKIN, None, r("349"), {}),
    ("DN_PNL_300", PL, "Manual feeding of PNL/editing, aircraft of 201 to 300 seats", "per flight", CHECKIN, None, r("410"), {}),
    ("DN_PNL_301", PL, "Manual feeding of PNL/editing, aircraft of 301 seats or more", "per flight", CHECKIN, None, r("471"), {}),
    ("DN_ADV_EDITING", PL, "Advanced flight editing (above standards and/or flight screening)", "as per separate agreement", CHECKIN, None, r(None), {}),
    ("DN_DOC_CHECK_GATE", PL, "Check of travel document, residence card, visa at the gate (45 min)", "per agent per flight", CHECKIN, None, r("195"), {}),
    ("DN_HANDBAG_DNATA", PL, "Excess hand baggage at gate (dnata tagging and ramp handling)", "per flight", CHECKIN, None, r("461"), {}),
    ("DN_HANDBAG_CARRIER", PL, "Excess hand baggage at gate (carrier tagging, dnata ramp handling)", "per flight", CHECKIN, None, r("234"), {}),
    ("DN_HANDBAG_CASH", PL, "Excess hand baggage and cash collection at gate (dnata tagging and ramp)", "per flight", CHECKIN, None, r("911"), {}),
    ("DN_HANDBAG_RECON", PL, "Full automated hand baggage reconciliation in BRS and carrier's DCS at gate", "per flight", CHECKIN, None, r("509"), {}),
    ("DN_API_MANUAL", PL, "Manual entry of API/APP data into DCS", "per flight", CHECKIN, None, r("195"), {}),
    ("DN_FREIGHTER_PAX", PL, "Passengers on freighter aircraft on arrival or departure", "per transportation", CHECKIN, None, r("455"), {}),
    ("DN_EXCESS_RATES", PL, "Update of excess baggage rates in DCS more than twice a year", "per additional update", CHECKIN, None, r("417"), {}),
    ("DN_OOG_CHECKIN", PL, "Out of gauge (OOG) handling at check-in", "per OOG bag", CHECKIN, None, r("45"), {}),
    # Others
    ("DN_INAD", PL, "Inadmissible passenger handling", "per passenger", OTHERS, None, r("174"), {}),
    ("DN_INAD_MEAL", PL, "Meals for inadmissible passenger", "per meal", OTHERS, None, r("35"), {}),
    ("DN_DEPU_T1_T3", PL, "Departing deportee (DEPU) and baggage at detention centre T1 and T3", "per passenger", OTHERS, None, r("150"), {}),
    ("DN_DEPU_T2_DWC", PL, "Departing deportee (DEPU) and baggage at detention centre T2 and DWC", "per passenger", OTHERS, None, r("450"), {}),
    ("DN_GATE_DOOR_CREW", PL, "Opening of the gate door for crew outside standard staff deployment", "by separate agreement", OTHERS, None, r(None), {}),
    ("DN_PBB_SIMULTANEOUS", PL, "Simultaneous positioning of passenger boarding bridges", "by separate agreement", OTHERS, None, r(None), {}),
    ("DN_PBB_REPOSITION", PL, "Additional removal and positioning of boarding bridge (extended ground time)", "per flight", OTHERS, None, r("133"), {}),
    # marhaba
    ("DN_MARHABA_MEET", PL, "marhaba meet and assist service", "by separate agreement", MARHABA, None, r(None), {}),
    ("DN_MARHABA_LOUNGE", PL, "marhaba lounge", "by separate agreement", MARHABA, None, r(None), {}),
    ("DN_MARHABA_DISRUPT", PL, "marhaba lounge during flight disruption (T1 4 hours; T2, DWC 2 hours)", "per passenger", MARHABA, None, r("103"),
     {"note": "dnata's October 2026 invoice shows 89.25"}),
    ("DN_TRANSFER_SINGLE", PL, "Inter-terminal passenger transfer with baggage identification, individual", "per passenger", MARHABA, None, r("200"), {}),
    ("DN_TRANSFER_GROUP", PL, "Inter-terminal passenger transfer, group (2nd passenger and above)", "per passenger", MARHABA, None, r("160"), {}),
    ("DN_TRANSFER_FAMILY", PL, "Inter-terminal passenger transfer, family (2 to 4 passengers)", "per family", MARHABA, None, r("300"), {}),
    ("DN_TRANSFER_FAM_ADD", PL, "Inter-terminal passenger transfer, family, additional passenger", "per additional passenger", MARHABA, None, r("50"), {}),
    # Ramp: baggage handling
    ("DN_AVI_DEP", PL, "Handling AVI as checked baggage on departure", "per AVI", BAGGAGE, None, r("443"), {}),
    ("DN_AVI_ARR", PL, "Handling AVI as checked baggage on arrival", "per AVI", BAGGAGE, None, r("121"), {}),
    ("DN_BAG_SEGREGATION", PL, "Additional / non-standard baggage segregation", "per segregation", BAGGAGE, None, r("293"), {}),
    ("DN_BAG_STANDBY", PL, "Baggage in stand-by or offloaded and then reloaded or offloaded in DCS", "per flight", BAGGAGE, None, r("845"), {}),
    ("DN_RETAG_MISSED", PL, "Retagging of missed connection bags (charged to the inbound carrier)", "per flight", BAGGAGE, None, r("174"), {}),
    ("DN_RETAG_DAMAGED", PL, "Retagging of damaged / unreadable baggage tags (inbound carrier)", "per flight", BAGGAGE, None, r("174"), {}),
    ("DN_LEFT_BEHIND", PL, "Left behind baggage handling, storage and screening airside", "per bag per day", BAGGAGE, None, r("22"), {}),
    # Ground support equipment
    # Invoiced per half hour (half the hourly rate), with the price list's one-hour minimum.
    ("DN_GPU_NB", PL, "Mobile GPU, narrow body", "per half hour or part (minimum 1 hour)", GSE, None, r("352.50"),
     {"min": "2", "up": True, "note": "price list AED 705 per hour"}),
    ("DN_GPU_WB", PL, "Mobile GPU, wide body (excluding B787 and A380)", HOUR, GSE, None, r("1018"), {"min": "1"}),
    ("DN_GPU_787_380", PL, "Mobile GPU, B787 and A380", HOUR, GSE, None, r("1527"), {"min": "1"}),
    ("DN_BRAKE_COOLING", PL, "Aircraft brake cooling", "per service", GSE, None, r("674"), {}),
    ("DN_FIXED_GPU_SUPPORT", PL, "Technical support for fixed ground power unit", "per service", GSE, None, r("195"), {}),
    ("DN_ACU_NB", PL, "Mobile ACU, narrow body", "per half hour or part (minimum 1 hour)", GSE, None, r("485.50"),
     {"min": "2", "up": True, "note": "price list AED 971 per hour"}),
    ("DN_ACU_WB", PL, "Mobile ACU, wide body (excluding B787 and A380)", HOUR, GSE, None, r("1286"), {"min": "1"}),
    ("DN_ACU_787_380", PL, "Mobile ACU, B787 and A380", HOUR, GSE, None, r("1929"), {"min": "1"}),
    ("DN_FIXED_ACU_SUPPORT", PL, "Technical support for fixed air conditioning unit", "per service", GSE, None, r("195"), {}),
    ("DN_ASU_NB", PL, "ASU, narrow body", "per start", GSE, None, r("1018"), {}),
    ("DN_ASU_NB_STANDBY", PL, "ASU on standby, not used (50% of AED 1,018)", "per start", GSE, None, r("509"), {}),
    ("DN_ASU_STANDBY_60", "invoice", "Stand by ASU (as invoiced)", "as invoiced (unit not stated)", GSE, None, r("60"),
     {"unclear": "on dnata's invoice at AED 60; not in the price list"}),
    ("DN_ASU_WB", PL, "ASU, wide body", "per start", GSE, None, r("1563"), {}),
    ("DN_HEADSET", PL, "Ramp to flight deck communication service (additional)", "per service", GSE, None, r("269"), {}),
    ("DN_CREW_BUS", PL, "Crew transport", "per bus per trip", GSE, None, r("429"), {}),
    ("DN_PAX_BUS", PL, "Dedicated / additional bus for passenger transport", "per bus per trip", GSE, None, r("478"), {}),
    ("DN_MDL_6T", PL, "Main deck loader, 6-7 tonnes", HOUR, GSE, None, r("965"), {"min": "1"}),
    ("DN_MDL_13T", PL, "Main deck loader, 13-18 tonnes", HOUR, GSE, None, r("1613"), {"min": "1"}),
    ("DN_MDL_18T", PL, "Main deck loader, 18-30 tonnes", HOUR, GSE, None, r("2398"), {"min": "1"}),
    ("DN_FORKLIFT_5T", PL, "Forklift 5 tons", HOUR, GSE, None, r("783"), {"min": "1"}),
    ("DN_FORKLIFT_12T", PL, "Forklift 12 tons", HOUR, GSE, None, r("858"), {"min": "1"}),
    ("DN_CONVEYOR", PL, "Mobile conveyor belt for upper or main deck loading", "per service", GSE, None, r("812"), {}),
    ("DN_TRACTOR", PL, "Tractor (with driver)", HOUR, GSE, None, r("328"), {"min": "1"}),
    ("DN_DOLLY", PL, "Dolly / trolley", HOUR, GSE, None, r("153"), {"min": "1"}),
    ("DN_STEPS_MOTOR", PL, "Passenger step, motorized (beyond the 2 steps and 60 minutes included)", HOUR, GSE, None, r("332"), {"min": "1"}),
    ("DN_STEPS_MANUAL", PL, "Passenger step, non-motorized", HOUR, GSE, None, r("208"), {"min": "1"}),
    # Moving of aircraft
    ("DN_VDGS", PL, "Visual docking guidance system (VDGS) operation", "per service", MOVING, None, r("20"), {}),
    ("DN_PUSHBACK", PL, "Pushback, additional (one included; excluding A380)", "per service", MOVING, None, r("705"), {}),
    ("DN_PUSHBACK_A380", PL, "Pushback A380", "per service", MOVING, None, r("846"), {}),
    ("DN_TOW_IN", PL, "Tow-in in case of short park (excluding A380)", "per service", MOVING, None, r("705"), {}),
    ("DN_TOW_IN_A380", PL, "Tow-in in case of short park A380", "per service", MOVING, None, r("846"), {}),
    ("DN_TOWING", PL, "Towing (inclusive of headsets)", "per tow", MOVING, None, r("1563"), {}),
    # Aircraft appearance
    ("DN_BELLY_WASH", PL, "Belly wet / dry wash", "by separate agreement", APPEARANCE, None, r(None), {}),
    ("DN_ADHOC_CABIN", PL, "Ad hoc cabin / galley cleaning and/or cabin dressing", "by separate agreement", APPEARANCE, None, r(None), {}),
    ("DN_EXT_CLEAN_SMALL", PL, "Exterior cleaning, small body aircraft", "per service", APPEARANCE, None, r("3419"), {}),
    ("DN_EXT_CLEAN_NB", PL, "Exterior cleaning, narrow body aircraft", "per service", APPEARANCE, None, r("6073"), {}),
    ("DN_EXT_CLEAN_WB", PL, "Exterior cleaning, wide body aircraft", "per service", APPEARANCE, None, r("9103"), {}),
    ("DN_EXT_CLEAN_A380", PL, "Exterior cleaning, special wide body (A380 and B747)", "per service", APPEARANCE, None, r("12013"), {}),
    ("DN_GEAR_WASH", PL, "Landing gear wash", "per service", APPEARANCE, None, r("1352"), {}),
    ("DN_DEEP_CLEAN", PL, "Deep cabin cleaning", "by separate agreement", APPEARANCE, None, r(None), {}),
    ("DN_CARPET_SHAMPOO", PL, "Carpet shampooing", "by separate agreement", APPEARANCE, None, r(None), {}),
    # Ancillary services
    ("DN_TOILET_NB", PL, "Toilet service, narrow body (transit and technical flights)", "per service", ANCILLARY, None, r("254"), {}),
    ("DN_TOILET_WB", PL, "Toilet service, wide body", "per service", ANCILLARY, None, r("567"), {}),
    ("DN_WATER_NB", PL, "Water service, narrow body (transit and technical flights)", "per service", ANCILLARY, None, r("254"), {}),
    ("DN_WATER_WB", PL, "Water service, wide body", "per service", ANCILLARY, None, r("567"), {}),
    ("DN_DRAIN_TANKS", PL, "Draining tanks", "per flight", ANCILLARY, None, r("436"), {}),
    ("DN_WATER_STERILIZE", PL, "Water sterilization", "per service", ANCILLARY, None, r("268"), {}),
    ("DN_CABIN_ITEMS", PL, "Unload, security screen, cabin items from hold to upper deck or back", "per flight", ANCILLARY, None, r("260"), {}),
    ("DN_STROLLER_ARR", PL, "Delivery of baby stroller on arrival at bridge or remote stand", "per flight", ANCILLARY, None, r("145"), {}),
    ("DN_OFFLOAD_TRANSPORT", PL, "Transport of offloaded cargo and mail from aircraft to warehouse", "per transport", ANCILLARY, None, r("276"), {}),
    ("DN_TRASH", PL, "Collection of trash / garbage bag at aircraft", "per service", ANCILLARY, None, r("153"), {}),
    ("DN_HOLD_CLEAN", PL, "Cleaning of cargo hold(s)", "per man-hour or part thereof", ANCILLARY, None, r("140"), {"min": "1"}),
    ("DN_BIOHAZARD", PL, "Biohazard removal and disposal", "per service", ANCILLARY, None, r("146"), {}),
    ("DN_DISINFECTION", PL, "Disinfection service", "by separate agreement", ANCILLARY, None, r(None), {}),
    ("DN_DISINSECTION", PL, "Disinsection service", "by separate agreement", ANCILLARY, None, r(None), {}),
    # Load control, communications and flight operations
    ("DN_MANUAL_LOADSHEET", PL, "Preparation of manual load sheet", "per flight", LOAD, None, r("417"), {}),
    ("DN_MVT_MESSAGES", PL, "Non-standard movement messages and reports, update / modification", "per flight", LOAD, None, r("69"), {}),
    ("DN_MET_BRIEFING", PL, "Collection and presentation of Met briefing only", "per flight", LOAD, None, r("147"), {}),
    ("DN_FLIGHT_PLAN", PL, "Printing and delivery of flight plan only", "per flight", LOAD, None, r("308"), {}),
    ("DN_GEN_DEC", PL, "Preparation of additional general declaration", "per flight", LOAD, None, r("167"), {}),
    ("DN_CREW_ADMIN", PL, "Crew administration", "by separate agreement", LOAD, None, r(None), {}),
    # Support services
    ("DN_STORAGE_SPACE", PL, "Provision of storage space for airline material", "by separate agreement", SUPPORT, None, r(None), {}),
    ("DN_COMPUTER", PL, "Computer system services", "by separate agreement", SUPPORT, None, r(None), {}),
    ("DN_ULD_STORAGE", PL, "Storage space for excess passenger / cargo ULDs", "per ULD per month (average)", SUPPORT, None, r("515"), {}),
    ("DN_PALLET_STACK", PL, "Preparation of excess station pallet inventories for transport", "per stack (25 pallets or less)", SUPPORT, None, r("375"), {}),
    ("DN_ULD_BUILD", PL, "Build-up of ULD on the ramp", "per ULD", SUPPORT, None, r("603"), {}),
    ("DN_ULD_DISMANTLE", PL, "Dismantling of mix loaded units on arrival", "per ULD", SUPPORT, None, r("174"), {}),
    ("DN_ULD_WRAP", PL, "Wrapping pallet / ULD with polythene sheet for bad weather", "per flight", SUPPORT, None, r("451"), {}),
    ("DN_ULD_DAMAGED", PL, "Storage of damaged ULD stock beyond 7 days", "per day per ULD", SUPPORT, None, r("34"), {}),
    ("DN_ULD_REPAIR", PL, "ULD repairs", "by separate agreement", SUPPORT, None, r(None), {}),
    ("DN_TRANSPORT_POINTS", PL, "Transportation between airport and other agreed points", "by separate agreement", SUPPORT, None, r(None), {}),
    ("DN_TERMINAL_TRANSPORT", PL, "Transport service between terminals of the same airport", "by separate agreement", SUPPORT, None, r(None), {}),
    ("DN_LABOUR_UNSKILLED", PL, "Unskilled labour", "per man-hour or part thereof", SUPPORT, None, r("146"), {"min": "1"}),
    ("DN_LABOUR_SKILLED", PL, "Skilled labour", "per man-hour or part thereof", SUPPORT, None, r("195"), {"min": "1"}),
    # Security
    ("DN_BAG_SCREENING", PL, "Additional baggage security screening at ramp", "per flight", SECURITY, None, r("1091"), {}),
    ("DN_LEVEL5_PAX", PL, "Passenger required for level 5 screening", "per passenger", SECURITY, None, r("741"), {}),
    ("DN_BAG_ID_RAMP", PL, "Security related baggage identification on ramp (50% of turnround)", "per flight", SECURITY, None, [], pct("50")),
    # Technical assistance
    ("DN_CHERRY_PICKER", PL, "Cherry picker hiring", HOUR, TECH, None, r("671"), {"min": "1"}),
    ("DN_CATTLE_STALL", PL, "Wooden cattle stall cleaning", "per service", TECH, None, r("550"), {}),
    ("DN_HORSE_STALL_DC8", PL, "Collapsible horse stall cleaning (DC-8)", "per service", TECH, None, r("550"), {}),
    ("DN_HORSE_STALL_MD", PL, "Main deck horse stall cleaning", "per service", TECH, None, r("550"), {}),
    ("DN_HORSE_RAMP", PL, "Horse ramp washing", "per service", TECH, None, r("275"), {}),
    ("DN_N2_TEST", PL, "Nitrogen bottle hydrostatic testing", "per service", TECH, None, r("138"), {}),
    ("DN_N2_REFILL", PL, "Nitrogen bottle refilling", "per service", TECH, None, r("220"), {}),
    ("DN_N2_VALVE", PL, "Nitrogen bottle valve replacement", "per service", TECH, None, r("165"), {}),
    ("DN_PALLET_CLEAN_10", PL, "Pallet cleaning, 10 feet", "per service", TECH, None, r("275"), {}),
    ("DN_PALLET_CLEAN_20", PL, "Pallet cleaning, 20 feet", "per service", TECH, None, r("440"), {}),
    ("DN_RECOVERY_DXB", PL, "Vehicle recovery within DXB airport premises", "per service", TECH, None, r("575"), {}),
    ("DN_RECOVERY_OUT", PL, "Vehicle recovery from outside DXB airport premises", "per service", TECH, None, r("1150"), {}),
    ("DN_ULD_CUTTING", PL, "Cutting of on-board stuck ULD container", "per service", TECH, None, r("575"), {}),
    ("DN_CAR_WASH", PL, "Car washing, manual service", "per service", TECH, None, r("83"), {}),
    ("DN_TECHNICIAN", PL, "Technician assistance", "per man-hour or part thereof", TECH, None, r("275"), {"min": "1"}),
    ("DN_REPAIR_MARKUP", PL, "Mark-up on repair material (25%)", "per item, at cost", TECH, None, r(None), {}),
]

# Price list: delayed baggage delivery by area, from DXB (T1 or T2) and from DWC.
DXB_DELIVERY = [
    ("Deira, Rashidiya, Garhoud", "58"), ("Baraha, Muteena, Hamriya", "64"), ("Mirdiff, Warqaa, Khawaneej", "72"),
    ("Oud Al Muteena, Mizhar", "79"), ("Al Mamzar, Al Twar, Al Muhaisna", "79"), ("Al Ghusais, Al Nahda", "79"),
    ("Ras Al Khor, Warsaan, Academic City, Silicon Oasis", "86"), ("Bur Dubai, Satwa, Karama, Jafliya, Diyafaa", "86"),
    ("Sh. Zayed Road, Umm Suqeim 1, Business Bay, Downtown, Jumeirah 1 and 2, Safa", "92"),
    ("After Safa park bridge, Jumeirah 3, Umm Suqeim 2 and 3, Al Qouz, to MOE bridge", "99"),
    ("Sh. Zayed Road after MOE, Sufouh, Barsha, Marina, JLT, JBR, Ranches, The Palm", "106"),
    ("Jebel Ali, Green Community, DWC, DIC, DIP", "113"), ("Sharjah and Ajman", "104"), ("Abu Dhabi, Umm Al Quwain", "199"),
    ("Ras Al Khaimah", "206"), ("Fujairah", "230"), ("Ruwais", "546"),
    ("Western region Abu Dhabi, Bida'a Zayed, Mirfa, Al Quaa, Al Ain, Al Jeer RAK", "546"), ("Sila, Ghuwaifat", "719"),
]
DWC_DELIVERY = [
    ("Deira, Rashidiya, Garhoud", "122"), ("Baraha, Muteena, Hamriya, Al Mamzar", "122"), ("Mirdiff, Warqaa, Khawaneej", "115"),
    ("Oud Al Muteena, Mizhar", "108"), ("Al Twar, Al Muhaisna", "101"), ("Al Ghusais, Al Nahda", "101"),
    ("Ras Al Khor, Warsaan, Academic City, Silicon Oasis", "108"), ("Bur Dubai, Satwa, Karama, Jafliya, Diyafaa", "109"),
    ("Sh. Zayed Road, Umm Suqeim 1, Business Bay, Downtown, Jumeirah 1 and 2, Safa", "118"),
    ("After Safa park bridge, Jumeirah 3, Umm Suqeim 2 and 3, Al Qouz, to MOE bridge", "125"),
    ("Sh. Zayed Road after MOE, Sufouh, Barsha, Marina, JLT, JBR, Ranches, The Palm", "138"),
    ("Jebel Ali, Green Community, DWC, DIC, DIP", "141"), ("Sharjah and Ajman", "201"),
    ("Abu Dhabi, Umm Al Quwain, Ras Al Khaimah", "223"), ("Fujairah", "247"), ("Ruwais", "546"),
    ("Western region Abu Dhabi, Bida'a Zayed, Mirfa, Al Quaa, Al Ain, Al Jeer RAK", "546"), ("Sila, Ghuwaifat", "719"),
]
for _airport, _rows in (("DXB", DXB_DELIVERY), ("DWC", DWC_DELIVERY)):
    for _i, (_area, _price) in enumerate(_rows, 1):
        SERVICES.append((f"DN_BAGDLV_{_airport}_{_i:02d}", PL, f"Delayed baggage delivery from {_airport}: {_area}", "per delivery",
                         DELIVERY, None, r(_price), {}))

# The lines of dnata's invoice (October 2026), in its order: already on every new Dubai flight at quantity 0.
PRESELECTED = [
    "DN_TURN_A319", "DN_TURN_A320", "DN_ECON_A319", "DN_ECON_A320", "DN_INAD", "DN_INAD_MEAL", "DN_WCHR_PSM", "DN_BRS", "DN_BAG_STANDBY", "DN_UMNR",
    "DN_LATE_16", "DN_LATE_60", "DN_LATE_121", "DN_LATE_241", "DN_LEFT_BEHIND", "DN_BAG_SEGREGATION", "DN_WCHR_NO_PSM",
    "DN_OFFLOAD_TRANSPORT", "DN_CANCEL_96H", "DN_CANCEL_12H", "DN_CANCEL_6H", "DN_GPU_NB", "DN_ACU_NB", "DN_GROUNDED",
    "DN_FIXED_GPU_SUPPORT", "DN_AVI_DEP", "DN_TOILET_NB", "DN_ASU_NB_STANDBY", "DN_PAX_BUS", "DN_GEN_DEC", "DN_CREW_BUS",
    "DN_BLIND_DEAF_PSM", "DN_MARHABA_DISRUPT", "DN_ASU_STANDBY_60", "DN_HEADSET", "DN_HANDBAG_DNATA", "DN_PNL_200",
    "DN_PUSHBACK", "DN_CHECKIN_ADDL", "DN_MET_BRIEFING",
]
# The invoice's own wording for its lines.
INVOICE_NAMES = {
    "DN_TURN_A319": "Turnaround handling A319", "DN_TURN_A320": "Turnaround handling A320",
    "DN_ECON_A319": "Economic Surcharge (A319)", "DN_ECON_A320": "Economic Surcharge (A320)",
    "DN_INAD": "Inadmissible pax handling", "DN_INAD_MEAL": "Meals for inadmissible pax", "DN_WCHR_PSM": "Normal wheelchair",
    "DN_BRS": "Baggage reconciliation system, outbound and transfer bag", "DN_BAG_STANDBY": "Airside offloading of no-show pax baggage",
    "DN_UMNR": "Unaccompanied minor", "DN_LATE_16": "Late arrival charges, 16 to 59 min (10%)",
    "DN_LATE_60": "Late arrival charges, 60 to 120 min (30%)", "DN_LATE_121": "Late arrival charges, 121 to 240 min (40%)",
    "DN_LATE_241": "Late arrival charges, 241 min or more (50%)", "DN_LEFT_BEHIND": "Left behind baggage handling at airside",
    "DN_BAG_SEGREGATION": "Non-standard baggage segregation", "DN_WCHR_NO_PSM": "Wheelchair last minute request",
    "DN_OFFLOAD_TRANSPORT": "Transport from aircraft to warehouse, offloaded cargo and mail",
    "DN_CANCEL_96H": "Flight cancellation charges, 96 to 12 hours notice (30%)",
    "DN_CANCEL_12H": "Flight cancellation charges, 12 to 6 hours notice (40%)",
    "DN_CANCEL_6H": "Flight cancellation charges, 6 hours or less notice (50%)",
    "DN_GPU_NB": "Mobile GPU", "DN_ACU_NB": "Mobile ACU", "DN_GROUNDED": "Extended ground time (15% per hour, at most 3 hours)",
    "DN_FIXED_GPU_SUPPORT": "Ground power unit aerobridge / pit", "DN_AVI_DEP": "Handled AVI as checked-in baggage on departure",
    "DN_TOILET_NB": "Toilet service", "DN_ASU_NB_STANDBY": "Stand by ASU", "DN_PAX_BUS": "Airside bussing for pax",
    "DN_GEN_DEC": "Preparation of additional general declaration", "DN_CREW_BUS": "Additional crew transport",
    "DN_BLIND_DEAF_PSM": "Deaf on PSM", "DN_MARHABA_DISRUPT": "marhaba lounge charges", "DN_ASU_STANDBY_60": "Stand by ASU (AED 60)",
    "DN_HEADSET": "Ramp to flight deck communication service", "DN_HANDBAG_DNATA": "Hand baggage, dnata tagging and handling",
    "DN_PNL_200": "Manual feeding of PNL, aircraft up to 200 seats", "DN_PUSHBACK": "Pushback",
    "DN_CHECKIN_ADDL": "Additional counter", "DN_MET_BRIEFING": "Collection and presentation of Met brief",
}
SERVICES = [(c, sec, INVOICE_NAMES.get(c, n), u, TURN if c in INVOICE_NAMES else cat, a, v, o) for c, sec, n, u, cat, a, v, o in SERVICES]


def apply_order(db: Session) -> None:
    _table.apply_order(db, SERVICES, PRESELECTED, 90, 100)


def upgrade(db: Session, contract, entered_by) -> list[str]:
    return _table.add_missing(db, __import__(__name__, fromlist=["x"]), contract, entered_by)


def summary() -> dict:
    return {"title": "Dubai, dnata", "reference": CONTRACT_REF, "vendor": VENDOR[1], "currency": CURRENCY,
            "station_hint": STATION_HINT, "valid_from": START.isoformat(), "valid_to": END.isoformat(), "services": len(SERVICES),
            "rates": _table.count_rates(SERVICES), "unclear": sum(1 for s in SERVICES if s[7].get("unclear"))}


def load(db, station, entered_by, demo: bool = False):
    return _table.load(db, __import__(__name__, fromlist=["x"]), station, entered_by, demo)
