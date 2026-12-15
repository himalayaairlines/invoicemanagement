# Qatar Aviation Services, Doha: how the agreement is held in the system

Source: Amendment No. 1 to Annex B 2.0, contract **QTR-CNT-2024-2130**, to the IATA SGHA of January 2018
(simplified procedure), between Himalaya Airlines and Qatar Aviation Services for Hamad International
Airport (DOH). Effective 1 April 2024, valid to 31 March 2027. All amounts in QAR.

The transcription lives in `backend/app/agreements/qas_doh.py`. This page is generated from it.
**Check every row against the signed paper copy before approving the rates.**

## Four amounts that could not be read with certainty

The scanned copy is distorted across a few rows of page 3. These four rates are loaded as unapproved
drafts, flagged "UNCLEAR IN SCAN", and are not used for any invoice until someone corrects them from the
original and a second administrator approves them (Administration > Rate versions > Correct).

| Section | Service | What the scan shows |
| --- | --- | --- |
| 4.3.4 | Operational flight plan, printing 50 to 150 pages | Reads as 116.00; row distorted |
| 4.3.5 | File the ATC flight plan | Ends in 7.00: could be 37.00, 57.00 or 97.00. Entered as 0.00 |
| (none) | FHL updating charges | Reads as 51.00; could be 61.00 |
| (none) | Customer services, lead agent (max 4 hours) | Reads as 422.00; first digit distorted, could be 122.00 |

One more row is slightly distorted but readable: section 3.8.1 (a-1), push back narrow body, reads 625.00
(the same as the wide body row beneath it). It is loaded as read; confirm it with the others.

## Contract terms taken from the document

| Term | Value | Where |
| --- | --- | --- |
| Validity | 1 April 2024 to 31 March 2027 | para 22.1 |
| Currency | QAR | throughout |
| Payment | Monthly invoice; within 30 days of the invoice date (or through the IATA Clearing House) | para 7.1 |
| Price fixing | All charges fixed until 31 March 2025 | para 22.3 |
| Escalation | From 1 April 2025: increase by the State of Qatar CPI of the previous 12 months, at least 2.5%, never a decrease | para 22.3 |
| To be informed | Items marked t.b.i are charged on quotation | note under the table |

The beneficiary bank details on page 3 are deliberately **not** stored in the system. Payment
instructions belong in Finance's own payment system, under its controls.

## How each kind of clause works in the system

| In the agreement | In the system |
| --- | --- |
| Turn rate changes on 1 August 2024 | Two dated rate versions; the flight date picks the rate |
| "per hour (minimum one hour)" | Minimum chargeable quantity 1: 0.5 h verified is charged as 1 h, so a vendor line for 1 h is correct |
| "minimum 4 hours" (supervisor) | Minimum chargeable quantity 4 |
| "per hour / part thereof" (manpower) | Part units rounded up: 1.5 h is charged as 2 h |
| "t.b.i" | No fixed rate. Each use raises "Quotation required"; the reviewer checks the quotation and records its reference |
| "1st push included on BHC" | Only *additional* pushes are a chargeable service. A billed push the sector manager marked not used is flagged "Confirmed not used" |
| Bands (baggage delivery by distance, flight plan by pages) | One service per band; the station records the band that applied |
| A319/A320 turn rate | The service can only be recorded on a flight whose aircraft type is A319 or A320 |
| 30 days from invoice date | Each invoice shows its due date and days overdue |
| CPI escalation | Administration > Contracts > Escalate rates creates draft rates from the notified percentage (refused below 2.5%); a second administrator approves them |

## Not in this document, needed from the airline

1. **Rates from 1 April 2025 onward.** The CPI percentage QAS applied on 1 April 2025 is not in the
   amendment, so the system has **no fixed rates after 31 March 2025**. Flights after that date show "No
   approved rate" until the notified rates are entered. Nothing has been estimated.
2. **Whether the increase repeats on 1 April 2026.** Paragraph 22.3 names 1 April 2025 only.
3. **Annex B 2.0, paragraph 1.1** (the services the turn rate already covers). Without it the system
   cannot flag a vendor charging separately for something included in basic handling.
4. **Ground power and air conditioning beyond the first hour:** charged by exact time, or by whole hours?
   Entered as exact time with a one-hour minimum.
5. **ULD plastic sheet and shrink wrap:** the unit is not stated (per sheet, per ULD, per flight?).
6. **Aircraft types other than A319/A320:** no turn rate is given.
7. **Tax:** the amendment does not mention it.
8. **Variance tolerance for QAR:** none is set, so any difference is flagged.

## Every row of the document (72 rate lines, 69 services)

| Section | Service | Unit | QAR | Rate period | Rule in the system | Code |
| --- | --- | --- | --- | --- | --- | --- |
| Annex B 1.2 | Turnaround handling A319/A320 | per turn | 12556 | 2024-04-01 to 2024-07-31 | A319/A320 only | `TURN_A320` |
| Annex B 1.2 | Turnaround handling A319/A320 | per turn | 13184 | 2024-08-01 to 2025-03-31 | A319/A320 only | `TURN_A320` |
| Annex B 1.2 | Cargo handling, import and export | per kg | 0.23 | 2024-04-01 to 2024-07-31 |  | `CARGO_IMPEXP` |
| Annex B 1.2 | Cargo handling, import and export | per kg | 0.25 | 2024-08-01 to 2025-03-31 |  | `CARGO_IMPEXP` |
| Annex B 1.2 | Cargo handling, transit | per kg | 0.11 | 2024-04-01 to 2024-07-31 |  | `CARGO_TRANSIT` |
| Annex B 1.2 | Cargo handling, transit | per kg | 0.12 | 2024-08-01 to 2025-03-31 |  | `CARGO_TRANSIT` |
| Annex B 1.2 | ULD build-up material: plastic sheet (if provided by QAS) | each (unit not stated) | 72 | 2024-04-01 to 2025-03-31 |  | `ULD_PLASTIC` |
| Annex B 1.2 | ULD build-up material: shrink wrap (if provided by QAS) | each (unit not stated) | 31 | 2024-04-01 to 2025-03-31 |  | `ULD_SHRINK` |
| 1.4 | Full station management (dedicated staff) | per month | t.b.i | 2024-04-01 to 2027-03-31 | on quotation | `STN_MGMT` |
| 1.4.1 (b) | Supervisor (non-exclusive, minimum 4 hours) | per hour | 128.00 | 2024-04-01 to 2025-03-31 | minimum 4 | `SUPERVISOR` |
| 2.1.3 (a)(1) | Unaccompanied minors | per passenger | 98.00 | 2024-04-01 to 2025-03-31 |  | `UMNR` |
| 2.1.3 (a)(2) | PRMs | per WCHR | 98.00 | 2024-04-01 to 2025-03-31 |  | `PRM_WCHR` |
| 2.1.3 (a)(4)(5) | Inadmissible passenger handling | per passenger | 132.00 | 2024-04-01 to 2025-03-31 |  | `INAD_PAX` |
| 2.1.3 (a)(6) | Ambulift | per trip | 502.00 | 2024-04-01 to 2025-03-31 |  | `AMBULIFT` |
| 2.1.3 (b)(7) | VIP lounge | per passenger | 226.00 | 2024-04-01 to 2025-03-31 |  | `VIP_LOUNGE` |
| 2.1.4 (b-1) | Meal vouchers | per voucher | 39.00 | 2024-04-01 to 2025-03-31 |  | `MEAL_VOUCHER` |
| 2.1.4 (b-3) | Landside ground transportation, VIP vehicle | per one way trip | t.b.i | 2024-04-01 to 2027-03-31 | on quotation | `LAND_VIP` |
| 2.1.4 (b-3) | Landside ground transportation, coach | per one way trip | t.b.i | 2024-04-01 to 2027-03-31 | on quotation | `LAND_COACH` |
| 2.1.4 (b-4) | Hotel accommodation | as per agreed rates | t.b.i | 2024-04-01 to 2027-03-31 | on quotation | `HOTEL_PAX` |
| 2.1.4 (a-5) | Personnel | per hour per agent | 97.00 | 2024-04-01 to 2025-03-31 |  | `PERSONNEL` |
| 2.1.5 | Storage of baggage in the bonded store | per bag per day exceeding 3 days | 36.40 | 2024-04-01 to 2025-03-31 |  | `BAG_STORAGE` |
| 2.1.8 (b-1) | Additional check-in counter | per check-in position per hour | 234.00 | 2024-04-01 to 2025-03-31 |  | `CHECKIN_ADDL` |
| 2.1.9 (a-e) | Ticketing / sales functions | per event | 31.00 | 2024-04-01 to 2025-03-31 |  | `TICKETING` |
| 2.2.15 (a) | Hand bag check (dedicated agent) | per agent | 97.00 | 2024-04-01 to 2025-03-31 |  | `HANDBAG_AGENT` |
| 2.2.15 (a) | Hand baggage (fee collection at the gate) | per flight | 313.00 | 2024-04-01 to 2025-03-31 |  | `HANDBAG_FEE` |
| 2.3.4 (a-5) | Delivery of mishandled baggage (up to 10 km) | per delivery | 56.00 | 2024-04-01 to 2025-03-31 |  | `BAG_DLV_10` |
| 2.3.4 (a-5) | Delivery of mishandled baggage (10.1 to 20 km) | per delivery | 96.00 | 2024-04-01 to 2025-03-31 |  | `BAG_DLV_20` |
| 2.3.4 (a-5) | Delivery of mishandled baggage (20.1 to 30 km) | per delivery | 135.00 | 2024-04-01 to 2025-03-31 |  | `BAG_DLV_30` |
| 2.3.4 (a-5) | Delivery of mishandled baggage (30.1 km onwards) | per delivery | 169.00 | 2024-04-01 to 2025-03-31 |  | `BAG_DLV_30P` |
| 3.4.1 (1) | Ground power unit 28V, narrow body | per hour (minimum one hour) | 625.00 | 2024-04-01 to 2025-03-31 | minimum 1 | `GPU_28V_NB` |
| 3.4.1 (1) | Ground power unit 115V, wide body | per hour (minimum one hour) | 738.00 | 2024-04-01 to 2025-03-31 | minimum 1 | `GPU_115V_WB` |
| 3.4.1 (3) | Air conditioner unit, single hose (narrow body) | per hour (minimum one hour) | 625.00 | 2024-04-01 to 2025-03-31 | minimum 1 | `ACU_NB` |
| 3.4.1 (3) | Air conditioner unit, double hose (wide body) | per hour (minimum one hour) | 851.00 | 2024-04-01 to 2025-03-31 | minimum 1 | `ACU_WB` |
| 3.4.1 (5) | Air starter unit, single hose (narrow body) | per engine start | 625.00 | 2024-04-01 to 2025-03-31 |  | `ASU_NB` |
| 3.4.1 (5) | Air starter unit, double hose (wide body) | per engine start | 738.00 | 2024-04-01 to 2025-03-31 |  | `ASU_WB` |
| 3.6.2 (a)(1) | Passenger bus | per bus, one way trip | 114.00 | 2024-04-01 to 2025-03-31 |  | `PAX_BUS` |
| 3.6.2 (a)(2) | Crew bus | per bus, one way trip | 114.00 | 2024-04-01 to 2025-03-31 |  | `CREW_BUS` |
| 3.6.9 | Safeguard of loads, valuables (mandatory) | per trip | 780.00 | 2024-04-01 to 2025-03-31 |  | `SAFEGUARD` |
| 3.8.1 (a-1) | Push back, narrow body (first push included in basic handling) | per additional push | 625.00 | 2024-04-01 to 2025-03-31 |  | `PUSH_ADDL_NB` |
| 3.8.1 (a-1) | Push back, wide body (first push included in basic handling) | per additional push | 625.00 | 2024-04-01 to 2025-03-31 |  | `PUSH_ADDL_WB` |
| 3.8.1 (a-2) | Towing, narrow body | per one way tow | 340.00 | 2024-04-01 to 2025-03-31 |  | `TOW_NB` |
| 3.8.1 (a-2) | Towing, wide body | per one way tow | 510.00 | 2024-04-01 to 2025-03-31 |  | `TOW_WB` |
| 3.10 | PPE equipment, narrow body | per flight | 269.00 | 2024-04-01 to 2025-03-31 |  | `PPE_NB` |
| 3.10 | PPE equipment, wide body | per flight | 456.00 | 2024-04-01 to 2025-03-31 |  | `PPE_WB` |
| 3.10.1/3.10.3 | Additional cabin cleaning, narrow body | per flight | 374.00 | 2024-04-01 to 2025-03-31 |  | `CLEAN_ADDL_NB` |
| 3.10.1/3.10.3 | Additional cabin cleaning, wide body | per flight | 625.00 | 2024-04-01 to 2025-03-31 |  | `CLEAN_ADDL_WB` |
| 3.10.2 | Disposal of waste, narrow body | per flight | 49.00 | 2024-04-01 to 2025-03-31 |  | `WASTE_NB` |
| 3.10.2 | Disposal of waste, wide body | per flight | 99.00 | 2024-04-01 to 2025-03-31 |  | `WASTE_WB` |
| 3.10.4 (a) | Cabin disinfection, narrow body aircraft | per flight | 862.00 | 2024-04-01 to 2025-03-31 |  | `DISINF_NB` |
| 3.10.4 (a) | Cabin disinfection, wide body aircraft | per flight | 1866.00 | 2024-04-01 to 2025-03-31 |  | `DISINF_WB` |
| 3.11 | Lavatory service, narrow or wide body | per one service | 436.00 | 2024-04-01 to 2025-03-31 |  | `LAVATORY` |
| 3.12 | Water service, narrow or wide body | per one service | 436.00 | 2024-04-01 to 2025-03-31 |  | `WATER` |
| 4.3.2 (b)(1) | Arrange for MET folder | per flight | 99.00 | 2024-04-01 to 2025-03-31 |  | `MET_FOLDER` |
| 4.3.4 | Operational flight plan, printing up to 50 pages | per flight | 99.00 | 2024-04-01 to 2025-03-31 |  | `OFP_50` |
| 4.3.4 | Operational flight plan, printing 50 to 150 pages | per flight | 116.00 | 2024-04-01 to 2025-03-31 | **UNCLEAR: amount reads as 116.00 but the row is distorted** | `OFP_150` |
| 4.3.4 | Operational flight plan, printing above 150 pages | per flight | 140.00 | 2024-04-01 to 2025-03-31 |  | `OFP_150P` |
| 4.3.5 | File the ATC flight plan | per flight filed | 0.00 | 2024-04-01 to 2025-03-31 | **UNCLEAR: amount is illegible: it ends in 7.00 (37.00, 57.00 or 97.00); entered as 0.00** | `ATC_FPL` |
|  | FWB/CBV updating charges | per transaction | 51.00 | 2024-04-01 to 2025-03-31 |  | `FWB_UPDATE` |
|  | FHL updating charges | per transaction | 51.00 | 2024-04-01 to 2025-03-31 | **UNCLEAR: amount reads as 51.00 but could be 61.00** | `FHL_UPDATE` |
|  | Customer services, lead agent (maximum 4 hours) | per flight | 422.00 | 2024-04-01 to 2025-03-31 | **UNCLEAR: amount reads as 422.00 but the first digit is distorted (could be 122.00)** | `LEAD_AGENT` |
|  | Customer services, lead agent: additional hour thereafter | per hour | 106.00 | 2024-04-01 to 2025-03-31 |  | `LEAD_AGENT_HR` |
| 4.4.2 | Crew hotel accommodation, layover | per room per night | t.b.i | 2024-04-01 to 2027-03-31 | on quotation | `CREW_HOTEL` |
| 4.4.3 | Crew transportation airport/hotel/airport | per coach per one way trip | t.b.i | 2024-04-01 to 2027-03-31 | on quotation | `CREW_TRANSPORT` |
| 4.4.4 | Crew coordination charges | per flight | 374.00 | 2024-04-01 to 2025-03-31 |  | `CREW_COORD` |
|  | Dedicated flight supervisor (3 hours) | per flight | 374.00 | 2024-04-01 to 2025-03-31 |  | `FLT_SUPERVISOR` |
| 6.2.1 (c)(2) | CUTE charges | per pax | 5.60 | 2024-04-01 to 2025-03-31 |  | `CUTE` |
| 6.2.1 (c)(2) | DCS (handling company) | per pax | 5.10 | 2024-04-01 to 2025-03-31 |  | `DCS` |
|  | Manpower (skilled) | per hour or part thereof | 97.00 | 2024-04-01 to 2025-03-31 | part units rounded up | `MANPOWER_SK` |
|  | Manpower (unskilled) | per hour or part thereof | 76.00 | 2024-04-01 to 2025-03-31 | part units rounded up | `MANPOWER_UNSK` |
| 7.1.4 (a)(1) | Automatic baggage reconciliation | per flight | 374.00 | 2024-04-01 to 2025-03-31 |  | `BAG_RECON` |
| 7.1.4 (a)(4) | Last minute offload baggage (LMC) | per flight | 502.00 | 2024-04-01 to 2025-03-31 |  | `LMC_OFFLOAD` |
| 7.1.4 (a)(2) | Reconciliation of boarding pass | per flight | 313.00 | 2024-04-01 to 2025-03-31 |  | `BP_RECON` |

## Loading it on a real system

```
python -m app.agreements.qas_doh --entered-by first.admin@<airline-domain> --station DOH
```

Everything is created as a **draft** entered by that administrator. A different administrator checks the
rows against the signed copy and uses Administration > Contracts > Approve drafts. The four unclear rows
stay drafts until corrected. Other stations' agreements are added the same way: a transcription module
per agreement, or by hand in Administration (Service catalogue, Contracts, Rate versions).
