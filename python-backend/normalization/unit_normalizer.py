"""
Canonical unit normalization for packaged commodity quantities (Phase 10D).
Supports g, kg, mg, ml, L, pieces/units/count and Indian commodity formats.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

MASS_TO_GRAMS = {
    "kg": 1000.0,
    "g": 1.0,
    "gm": 1.0,
    "gms": 1.0,
    "gram": 1.0,
    "grams": 1.0,
    "mg": 0.001,
}

VOLUME_TO_ML = {
    "l": 1000.0,
    "ltr": 1000.0,
    "ltrs": 1000.0,
    "litre": 1000.0,
    "liter": 1000.0,
    "litres": 1000.0,
    "liters": 1000.0,
    "ml": 1.0,
}

COUNT_UNITS = {
    "pcs": "pcs",
    "pc": "pcs",
    "piece": "pcs",
    "pieces": "pcs",
    "nos": "pcs",
    "no": "pcs",
    "unit": "pcs",
    "units": "pcs",
    "count": "pcs",
}

QTY_RE = re.compile(
    r"^\s*(?:net\s*(?:qty|quantity|wt\.?|weight|vol\.?|volume|content\.?)\s*[:\-\.\|]?\s*)?"
    r"(-?\d+(?:\.\d+)?)\s*"
    r"(kg|g|gm|gms|gram|grams|mg|ml|l|ltr|ltrs|litre|liter|litres|liters|pcs|pc|piece|pieces|nos|no|unit|units|count)\b",
    re.IGNORECASE,
)


def _format_num(val: float) -> str:
    if abs(val - round(val)) < 1e-9:
        return str(int(round(val)))
    return f"{val:.4f}".rstrip("0").rstrip(".")


def normalize_quantity(raw_value: Optional[str]) -> Dict[str, Any]:
    """
    Normalize a raw quantity string into canonical base units:
    - Mass (kg, g, mg) -> canonicalUnit 'g'
    - Volume (L, ml) -> canonicalUnit 'ml'
    - Count (pieces, units, pcs, nos, count) -> canonicalUnit 'pcs'
    Preserves rawValue and rejects zero/negative/unparseable values.
    """
    if raw_value is None:
        return {"valid": False, "rawValue": None, "normalizedValue": None, "canonicalUnit": None, "canonicalValue": None}

    text = str(raw_value).strip()
    if not text or re.search(r"not_detected|manual verification required|not visible", text, re.IGNORECASE):
        return {"valid": False, "rawValue": text or None, "normalizedValue": None, "canonicalUnit": None, "canonicalValue": None}

    match = QTY_RE.match(text)
    if not match:
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "canonicalValue": None,
            "reason": "unrecognized_quantity_format",
        }

    num = float(match.group(1))
    raw_unit = match.group(2).lower()
    if num <= 0:
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "canonicalValue": None,
            "reason": "non_positive_quantity",
        }

    if raw_unit in MASS_TO_GRAMS:
        canonical_val = round(num * MASS_TO_GRAMS[raw_unit], 4)
        canonical_unit = "g"
        display_unit = "kg" if raw_unit == "kg" else ("mg" if raw_unit == "mg" else "g")
    elif raw_unit in VOLUME_TO_ML:
        canonical_val = round(num * VOLUME_TO_ML[raw_unit], 4)
        canonical_unit = "ml"
        display_unit = "ml" if raw_unit == "ml" else "L"
    elif raw_unit in COUNT_UNITS:
        canonical_val = round(num, 4)
        canonical_unit = "pcs"
        display_unit = "pcs"
    else:
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "canonicalValue": None,
            "reason": "unsupported_quantity_unit",
        }

    return {
        "valid": True,
        "rawValue": text,
        "normalizedValue": f"{_format_num(canonical_val)} {canonical_unit}",
        "canonicalValue": canonical_val,
        "canonicalUnit": canonical_unit,
        "originalNumericValue": num,
        "originalUnit": display_unit,
    }
