"""
Field-aware OCR noise rejection, contextual optical cleanup, and manual-review
safety checks for NetQ Check Phase 10C.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

VALID_SHORT_BRAND_RE = re.compile(r"^[A-Z0-9][A-Z0-9&]{1,3}$")


def is_non_price_identifier(num_str: str, context_line: str = "") -> bool:
    """Filter out PIN codes, phone numbers, FSSAI numbers, barcodes, and batch IDs."""
    clean_digits = re.sub(r"\D", "", num_str or "")

    # 1. PIN codes (6 digits in postal/city context)
    if (
        re.search(
            r"pin|postal|code|bhopal|delhi|mumbai|bangalore|kolkata|chennai|rajkot|\b\d{6}\b",
            context_line,
            re.IGNORECASE,
        )
        and len(clean_digits) == 6
    ):
        return True

    # 2. Phone / Helpline numbers
    if (
        re.search(r"care|helpline|call|phone|tel|mobile|toll\s*free|1800", context_line, re.IGNORECASE)
        or (len(clean_digits) == 10 and bool(re.match(r"^[6-9]", clean_digits)))
        or clean_digits.startswith("1800")
    ):
        return True

    # 3. FSSAI License Number (14 digits)
    if re.search(r"fssai|lic|license", context_line, re.IGNORECASE) or len(clean_digits) == 14:
        return True

    # 4. Barcodes / EAN / UPC (8-14 digits without decimal point)
    if 8 <= len(clean_digits) <= 14 and "." not in (num_str or ""):
        return True

    # 5. Batch / Lot numbers
    if re.search(r"batch|lot|b\.?\s*no", context_line, re.IGNORECASE):
        return True

    return False


def safe_contextual_clean(raw_text: str) -> str:
    """
    Repair common OCR character confusions only when bounded by explicit statutory context.
    Never performs blind global character replacements.
    """
    if not raw_text or not isinstance(raw_text, str):
        return ""

    text = raw_text.replace("\r\n", "\n")
    # M.R.P. followed by 'l' before digits -> '1'
    text = re.sub(
        r"(m\.?r\.?p\.?\s*[:\-]?\s*(?:rs\.?|₹|inr)?\s*)l(\d+)",
        r"\g<1>1\g<2>",
        text,
        flags=re.IGNORECASE,
    )
    # M.R.P. decimal comma confusion like "32,00" -> "32.00"
    text = re.sub(
        r"((?:m\.?\s*r\.?\s*p\.?|m\.?\s*a\.?\s*p\.?|maximum\s*retail\s*price)[^\n]{0,30}?\b\d+),(\d{2})\b",
        r"\g<1>.\g<2>",
        text,
        flags=re.IGNORECASE,
    )
    # Net Qty / Wt followed by 'O' before digits -> '0'
    text = re.sub(
        r"(net\s*(?:qty|quantity|wt|weight|vol|volume)\s*[:\-]?\s*)O(\d+)",
        r"\g<1>0\g<2>",
        text,
        flags=re.IGNORECASE,
    )
    return text


def assess_declaration_value_quality(
    field_key: str,
    value: Optional[str],
    confidence: float = 0.0,
) -> Dict[str, Any]:
    """
    Validate extracted declaration syntax & OCR quality.
    Returns {isValid, needsReview, reason}.
    """
    if value is None:
        return {"isValid": False, "needsReview": False, "reason": "empty"}
    text = str(value).strip()
    if not text:
        return {"isValid": False, "needsReview": False, "reason": "empty"}

    conf = float(confidence or 0.0)

    if field_key == "mrp":
        num_match = re.search(r"(\d+(?:,\d{3})*(?:\.\d{1,2})?)", text)
        amount = float(num_match.group(1).replace(",", "")) if num_match else 0.0
        has_currency = bool(re.search(r"₹|rs\.?|inr", text, re.IGNORECASE))
        if not num_match or amount <= 0 or amount >= 100000 or not has_currency:
            return {"isValid": False, "needsReview": False, "reason": "malformed_or_zero_mrp"}
        is_single_digit_no_dec = amount < 10 and not re.search(r"\.\d{1,2}", text)
        needs_review = is_single_digit_no_dec or (0 < conf < 0.75)
        return {
            "isValid": True,
            "needsReview": needs_review,
            "reason": "incomplete_single_digit_mrp" if is_single_digit_no_dec else None,
        }

    if field_key == "netQuantity":
        qty_match = re.match(
            r"^(\d+(?:\.\d+)?)\s*(kg|g|gm|gms|gram|grams|ml|l|ltr|ltrs|litre|liter|litres|liters|mg|pcs|pc|pieces|nos|units|unit)\b",
            text,
            re.IGNORECASE,
        )
        amount = float(qty_match.group(1)) if qty_match else 0.0
        if not qty_match or amount <= 0:
            return {"isValid": False, "needsReview": False, "reason": "malformed_or_zero_quantity"}
        return {"isValid": True, "needsReview": 0 < conf < 0.75, "reason": None}

    if field_key in ("manufactureDate", "expiryDate"):
        num_date = re.match(r"^(\d{2})[\/.\-](\d{2,4})(?:[\/.\-](\d{2,4}))?$", text)
        if num_date:
            first = int(num_date.group(1))
            second = int(num_date.group(2))
            valid_two_part = not num_date.group(3) and 1 <= first <= 12
            valid_three_part = bool(num_date.group(3)) and 1 <= first <= 31 and 1 <= second <= 12
            if not valid_two_part and not valid_three_part:
                return {"isValid": False, "needsReview": False, "reason": "invalid_calendar_date"}
        elif (
            not re.match(
                r"^(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s*[\/\-\s]?\s*\d{2,4}$",
                text,
                re.IGNORECASE,
            )
            and not re.match(r"^\d+\s*(?:months?|days?|years?)", text, re.IGNORECASE)
        ):
            return {"isValid": False, "needsReview": False, "reason": "malformed_date_format"}
        return {"isValid": True, "needsReview": 0 < conf < 0.75, "reason": None}

    if field_key == "unitSalePrice":
        rate_match = re.search(r"\d+(?:\.\d+)?", text)
        has_rate = bool(rate_match and float(rate_match.group(0)) > 0)
        has_currency = bool(re.search(r"₹|rs\.?|inr", text, re.IGNORECASE))
        has_unit = bool(re.search(r"(?:per|\/)\s*(?:100\s*g|100\s*ml|kg|g|gm|ml|l|ltr|unit|pc)", text, re.IGNORECASE))
        if not has_rate or not has_currency or not has_unit:
            return {"isValid": False, "needsReview": False, "reason": "malformed_unit_sale_price"}
        return {"isValid": True, "needsReview": 0 < conf < 0.75, "reason": None}

    if field_key == "countryOfOrigin":
        return {"isValid": True, "needsReview": 0 < conf < 0.75, "reason": None}

    if field_key == "consumerCare":
        has_email = bool(re.search(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", text, re.IGNORECASE))
        has_phone = bool(re.search(r"(?:\d[\s\-().]*){7,}", text))
        if has_email or has_phone:
            return {"isValid": True, "needsReview": conf < 0.75, "reason": None}

    non_space = re.sub(r"\s+", "", text)
    alnum_count = len(re.findall(r"[a-zA-Z0-9\u0900-\u097F]", non_space))
    alpha_count = len(re.findall(r"[a-zA-Z\u0900-\u097F]", non_space))
    alnum_ratio = (alnum_count / len(non_space)) if non_space else 0.0

    if alnum_count == 0 or alnum_ratio < 0.50 or re.search(r"_{2,}|—{2,}|={2,}|[»«]{1,}", text):
        return {"isValid": False, "needsReview": False, "reason": "symbol_or_artifact_dominated"}

    tokens = [t for t in text.split() if t]
    symbol_tokens = [
        t for t in tokens if len(re.sub(r"[a-zA-Z0-9\u0900-\u097F]", "", t)) >= len(t)
    ]
    if len(tokens) >= 2 and len(symbol_tokens) / len(tokens) >= 0.30:
        return {"isValid": False, "needsReview": False, "reason": "excessive_symbol_tokens"}

    if field_key == "brand":
        if re.search(r"[:;!?]$", text):
            return {"isValid": False, "needsReview": False, "reason": "trailing_punctuation_fragment"}
        if VALID_SHORT_BRAND_RE.match(text):
            return {"isValid": True, "needsReview": conf < 0.75, "reason": None}
        if alpha_count < 3:
            return {"isValid": False, "needsReview": False, "reason": "insufficient_alphabetic_content"}
        return {"isValid": True, "needsReview": conf < 0.75, "reason": None}

    if field_key == "productName":
        if alpha_count < 3:
            return {"isValid": False, "needsReview": False, "reason": "insufficient_alphabetic_content"}
        short_frags = [t for t in tokens if len(re.sub(r"[^a-zA-Z]", "", t)) <= 2]
        if len(tokens) >= 4 and len(short_frags) / len(tokens) > 0.50:
            return {"isValid": False, "needsReview": False, "reason": "fragment_dominated"}
        needs_review = conf < 0.75 or (len(tokens) >= 4 and len(short_frags) >= 2)
        return {"isValid": True, "needsReview": needs_review, "reason": None}

    words = re.findall(r"[a-zA-Z\u0900-\u097F]{3,}", text)
    if len(words) < 2:
        return {"isValid": False, "needsReview": False, "reason": "insufficient_words"}
    return {"isValid": True, "needsReview": conf < 0.75, "reason": None}
