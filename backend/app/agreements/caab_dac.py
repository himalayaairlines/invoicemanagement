"""Dhaka (DAC): the passenger taxes and fees billed by the Civil Aviation Authority of Bangladesh (CAAB), from the
station's "APT TAXES" sheet (DAC_CAAB_TAX.xlsx). They are levied per passenger departing Bangladesh, some in
Bangladesh taka and some in US dollars; the system holds one currency per contract, so CAAB is two contracts:
caab_dac_bdt (OW, FATT, BD, E5 on BD) and caab_dac_usd (P7, P8, E5 on P7 and P8). Both are on the airport
invoice and both start at 16 August 2020 (P7 "TKT/TVL ON/AFTER 16AUG20"), with no end date.

Every line is per departing passenger and fills from Total POB on a departure: change it for the exempt passengers
(infants, transit/transfer within 24 or 72 hours, crew on duty, diplomats and the others in the sheet).
E5, VAT 15%, is held as its amount per passenger: 75 BDT on BD 500; USD 0.75 on P7 5 and USD 0.90 on P8 6.
"""
from sqlalchemy.orm import Session

from . import _table

EXEMPT = {
    "OW": "infants under 2 without a seat, foreign diplomats, transit/transfer up to 24 hours",
    "FATT": "transit within 72 hours, Bangladeshi airline staff on ID tickets, infants under 5, cancer patients, stretchers, "
            "blind persons, crew on duty, diplomats and families, UN officials and families, Haj/Umrah visa holders",
    "P7": "crew on duty, online or interline transfer up to and including 24 hours",
    "P8": "crew on duty, online or interline transfer up to and including 24 hours",
    "BD": "heads of state or government and entourage, state guests, transit passengers leaving by the same or next "
          "flight without a scheduled night stop, children under 2",
    "E5": "infants under 2 without a seat, domestic transit legs within 24 hours, international transit within 24 hours",
}


def note(code: str) -> dict:
    return {"note": "exempt: " + EXEMPT[code]}


def apply(db: Session, mod) -> None:
    _table.apply_order(db, mod.SERVICES, mod.PRESELECTED, mod.ORDER[0], mod.ORDER[1])
