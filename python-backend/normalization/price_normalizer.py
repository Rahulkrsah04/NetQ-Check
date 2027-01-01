"""
Indian currency MRP & Unit Sale Price normalization and validation (Phase 10D).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from parser.noise_guard import is_non_price_identifier

PRICE_AMOUNT_RE = re.compile(r"(\d+(?:,\d{3})*(?:\.\d{1,2})?|\d+,\d{2})")
CURRENCY_RE = re.compile(r"₹|\b(?:rs\.?|inr|re\.?)\b", re.IGNORECASE)
DATE_LIKE_RE = re.compile(r"^\s*\d{1,2}[\/.\-]\d{2,4}(?:[\/.\-]\d{2,4})?\s*$")
USP_UNIT_RE = re.compile(r"(?:per|\/)\s*(100\s*g|100\s*ml|kg|g|gm|ml|l|ltr|unit|pc)", re.IGNORECASE)


def _invalid_price_token(text: str, match: re.Match) -> Optional[str]:
    """Never silently remove a negative sign or accept a truncated numeric token."""
    prefix = text[:match.start(1)]
    suffix = text[match.end(1):]
    if re.search(r"[-−]\s*$", prefix) or re.match(r"^\s*[-−]\s*(?:₹|rs\.?|inr|re\.?)", prefix, re.I):
        return "negative_price"
    if re.match(r"\d|[.,]\d", suffix):
        return "malformed_price_amount"
    return None


def normalize_mrp(raw_value: Optional[str]) -> Dict[str, Any]:
    """
    Parse Indian currency formats (₹, Rs., INR, OCR decimal commas) into numeric INR value.
    Rejects batch numbers, dates, barcodes, PIN codes, and non-positive values.
    """
    if raw_value is None:
        return {"valid": False, "rawValue": None, "normalizedValue": None, "canonicalUnit": None, "amount": None}

    text = str(raw_value).strip()
    if not text or re.search(r"not_detected|manual verification required|not visible", text, re.IGNORECASE):
        return {"valid": False, "rawValue": text or None, "normalizedValue": None, "canonicalUnit": None, "amount": None}

    if DATE_LIKE_RE.match(text):
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "amount": None,
            "reason": "date_not_price",
        }

    # Reject unit sale prices if passed to MRP normalizer
    if USP_UNIT_RE.search(text):
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "amount": None,
            "reason": "unit_sale_price_not_mrp",
        }

    # Repair contextual OCR decimal comma like "32,00" -> "32.00"
    cleaned = re.sub(r"\b(\d+),(\d{2})\b", r"\1.\2", text)
    m = PRICE_AMOUNT_RE.search(cleaned)
    if not m:
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "amount": None,
            "reason": "no_numeric_price",
        }

    invalid_reason = _invalid_price_token(cleaned, m)
    if invalid_reason:
        return {"valid": False, "rawValue": text, "normalizedValue": None,
                "canonicalUnit": None, "amount": None, "reason": invalid_reason}

    num_token = m.group(1)
    if is_non_price_identifier(num_token, text):
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "amount": None,
            "reason": "non_price_identifier",
        }

    amount = round(float(num_token.replace(",", "")), 2)
    if amount <= 0 or amount >= 100000:
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "amount": None,
            "reason": "out_of_range_mrp",
        }

    has_currency = bool(CURRENCY_RE.search(text))
    if not has_currency:
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "amount": None,
            "reason": "missing_currency_indicator",
        }

    has_tax_clause = bool(re.search(r"incl\.?\s*(?:of\s*)?(?:all\s*)?tax|inclusive\s*of\s*all\s*tax", text, re.IGNORECASE))
    needs_review = amount < 10 and not re.search(r"\.\d{1,2}", num_token)

    return {
        "valid": True,
        "rawValue": text,
        "normalizedValue": f"{amount:.2f} INR",
        "amount": amount,
        "currency": "INR",
        "canonicalUnit": "INR",
        "hasTaxClause": has_tax_clause,
        "hasCurrencySymbol": has_currency,
        "needsReview": needs_review,
        "reason": "incomplete_single_digit_mrp" if needs_review else None,
    }


def normalize_unit_sale_price(raw_value: Optional[str]) -> Dict[str, Any]:
    """Normalize Unit Sale Price (e.g. 'Rs. 28.00 / kg') into numeric INR per reference unit."""
    if raw_value is None:
        return {"valid": False, "rawValue": None, "normalizedValue": None, "canonicalUnit": None, "amount": None}

    text = str(raw_value).strip()
    if not text:
        return {"valid": False, "rawValue": None, "normalizedValue": None, "canonicalUnit": None, "amount": None}

    unit_m = USP_UNIT_RE.search(text)
    if not unit_m or not CURRENCY_RE.search(text):
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "amount": None,
            "reason": "malformed_unit_sale_price",
        }

    cleaned = re.sub(r"\b(\d+),(\d{2})\b", r"\1.\2", text)
    num_m = PRICE_AMOUNT_RE.search(cleaned)
    if not num_m:
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "amount": None,
            "reason": "missing_usp_amount",
        }

    invalid_reason = _invalid_price_token(cleaned, num_m)
    if invalid_reason:
        return {"valid": False, "rawValue": text, "normalizedValue": None,
                "canonicalUnit": None, "amount": None, "reason": invalid_reason}

    amount = round(float(num_m.group(1).replace(",", "")), 2)
    if amount <= 0 or amount >= 100000:
        return {
            "valid": False,
            "rawValue": text,
            "normalizedValue": None,
            "canonicalUnit": None,
            "amount": None,
            "reason": "out_of_range_usp",
        }

    per_unit = re.sub(r"\s+", "", unit_m.group(1)).lower()
    if per_unit in ("l", "ltr"):
        per_unit = "L"
    elif per_unit == "gm":
        per_unit = "g"

    return {
        "valid": True,
        "rawValue": text,
        "normalizedValue": f"{amount:.2f} INR / {per_unit}",
        "amount": amount,
        "perUnit": per_unit,
        "currency": "INR",
        "canonicalUnit": f"INR/{per_unit}",
    }
