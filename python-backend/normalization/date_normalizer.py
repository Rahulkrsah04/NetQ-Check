"""
Date validation and normalization for packaged commodity declarations (Phase 10D).
Supports DD/MM/YYYY, DD-MM-YYYY, MM/YYYY, month-name/year, and explicit shelf life.
Preserves month/year-only declarations without inventing a day.
"""

from __future__ import annotations

import calendar
import re
from typing import Any, Dict, Optional

MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def _expand_year(y_str: str) -> int:
    y = int(y_str)
    return 2000 + y if len(y_str) == 2 else y


def normalize_date(raw_value: Optional[str]) -> Dict[str, Any]:
    """
    Validate and normalize dates without inventing missing day components or inferring
    expiry dates from manufacturing dates without explicit shelf-life declarations.
    """
    if raw_value is None:
        return {"valid": False, "rawValue": None, "normalizedValue": None, "canonicalUnit": None}

    text = str(raw_value).strip()
    if not text or re.search(r"not_detected|not visible", text, re.IGNORECASE):
        return {"valid": False, "rawValue": text or None, "normalizedValue": None, "canonicalUnit": None}

    # 1. Explicit shelf-life duration (e.g. "12 months from packaging")
    dur_m = re.match(
        r"^(\d+)\s*(months?|days?|years?)(?:\s+from\s+.+)?$",
        text,
        re.IGNORECASE,
    )
    if dur_m:
        qty = int(dur_m.group(1))
        if qty <= 0:
            return {"valid": False, "rawValue": text, "normalizedValue": None, "canonicalUnit": None, "reason": "non_positive_duration"}
        return {
            "valid": True,
            "rawValue": text,
            "normalizedValue": re.sub(r"\s+", " ", text).strip(),
            "canonicalUnit": "DURATION",
            "durationValue": qty,
            "durationUnit": dur_m.group(2).lower(),
            "precision": "DURATION",
        }

    # 2. DD/MM/YYYY or DD-MM-YYYY or DD.MM.YYYY
    dmy_m = re.match(r"^(\d{1,2})[\/.\-](\d{1,2})[\/.\-](\d{2,4})$", text)
    if dmy_m:
        day = int(dmy_m.group(1))
        month = int(dmy_m.group(2))
        year = _expand_year(dmy_m.group(3))
        if not (1 <= month <= 12 and 1990 <= year <= 2099):
            return {"valid": False, "rawValue": text, "normalizedValue": None, "canonicalUnit": None, "reason": "invalid_calendar_date"}
        max_day = calendar.monthrange(year, month)[1]
        if not (1 <= day <= max_day):
            return {"valid": False, "rawValue": text, "normalizedValue": None, "canonicalUnit": None, "reason": "invalid_calendar_date"}
        return {
            "valid": True,
            "rawValue": text,
            "normalizedValue": f"{day:02d}/{month:02d}/{year:04d}",
            "canonicalUnit": "DD/MM/YYYY",
            "day": day,
            "month": month,
            "year": year,
            "precision": "DAY",
        }

    # 3. DD MMM YYYY (e.g. "15 Sep 2026")
    d_mon_y_m = re.match(r"^(\d{1,2})\s*[\/\-\s]\s*([a-z]{3,9})\s*[\/\-\s]\s*(\d{2,4})$", text, re.IGNORECASE)
    if d_mon_y_m and d_mon_y_m.group(2).lower() in MONTH_MAP:
        day = int(d_mon_y_m.group(1))
        month = MONTH_MAP[d_mon_y_m.group(2).lower()]
        year = _expand_year(d_mon_y_m.group(3))
        if not (1990 <= year <= 2099 and 1 <= day <= calendar.monthrange(year, month)[1]):
            return {"valid": False, "rawValue": text, "normalizedValue": None, "canonicalUnit": None, "reason": "invalid_calendar_date"}
        return {
            "valid": True,
            "rawValue": text,
            "normalizedValue": f"{day:02d}/{month:02d}/{year:04d}",
            "canonicalUnit": "DD/MM/YYYY",
            "day": day,
            "month": month,
            "year": year,
            "precision": "DAY",
        }

    # 4. MM/YYYY or MM/YY
    my_m = re.match(r"^(\d{1,2})[\/.\-](\d{2,4})$", text)
    if my_m:
        month = int(my_m.group(1))
        year = _expand_year(my_m.group(2))
        if not (1 <= month <= 12 and 1990 <= year <= 2099):
            return {"valid": False, "rawValue": text, "normalizedValue": None, "canonicalUnit": None, "reason": "invalid_month_or_year"}
        return {
            "valid": True,
            "rawValue": text,
            "normalizedValue": f"{month:02d}/{year:04d}",
            "canonicalUnit": "MM/YYYY",
            "day": None,
            "month": month,
            "year": year,
            "precision": "MONTH",
        }

    # 5. MMM/YY or Month YYYY (e.g. "SEP/26", "August 2028")
    mon_y_m = re.match(r"^([a-z]{3,9})\s*[\/.\-\s]?\s*(\d{2,4})$", text, re.IGNORECASE)
    if mon_y_m and mon_y_m.group(1).lower() in MONTH_MAP:
        month = MONTH_MAP[mon_y_m.group(1).lower()]
        year = _expand_year(mon_y_m.group(2))
        if not (1990 <= year <= 2099):
            return {"valid": False, "rawValue": text, "normalizedValue": None, "canonicalUnit": None, "reason": "invalid_year"}
        return {
            "valid": True,
            "rawValue": text,
            "normalizedValue": f"{month:02d}/{year:04d}",
            "canonicalUnit": "MM/YYYY",
            "day": None,
            "month": month,
            "year": year,
            "precision": "MONTH",
        }

    return {
        "valid": False,
        "rawValue": text,
        "normalizedValue": None,
        "canonicalUnit": None,
        "reason": "unrecognized_date_format",
    }
