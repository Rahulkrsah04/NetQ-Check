"""
Top-level Python Data Normalization & Validation contract (Phase 10D).
"""

from __future__ import annotations

import re
import calendar
from datetime import date
from typing import Any, Dict, Optional

from parser.declaration_parser import ALL_DECLARATION_FIELDS

from .contact_normalizer import normalize_consumer_care, normalize_manufacturer
from .date_normalizer import normalize_date
from .price_normalizer import normalize_mrp, normalize_unit_sale_price
from .unit_normalizer import normalize_quantity


def _clean_plain_text(val: Optional[str]) -> Optional[str]:
    if val is None:
        return None
    cleaned = re.sub(r"\s+", " ", str(val)).strip()
    return cleaned or None


def normalize_declaration_field(field_key: str, field_record: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Normalize a single declaration record while strictly preserving:
    - originalValue, confidence, sourceImageId, sourceImageType, boundingBox,
      manualVerificationRequired, rejectedAsNoise, rejectionReason, manualOverride
    - Invalid values never silently become valid; missing values stay NOT_DETECTED.
    """
    rec = dict(field_record or {})
    raw_val = rec.get("value")
    orig_val = rec.get("originalValue") if rec.get("originalValue") is not None else raw_val
    conf = float(rec.get("confidence") or 0.0)
    manual_req = bool(rec.get("manualVerificationRequired"))
    rejected = bool(rec.get("rejectedAsNoise"))
    rejection_reason = rec.get("rejectionReason")
    manual_override = bool(rec.get("manualOverride"))

    base = {
        "key": field_key,
        "value": raw_val,
        "originalValue": orig_val,
        "normalizedValue": None,
        "canonicalValue": None,
        "canonicalUnit": None,
        "parsedDetails": None,
        "confidence": conf,
        "status": rec.get("status") or ("REJECTED_NOISE" if rejected else "NOT_DETECTED"),
        "sourceImageId": rec.get("sourceImageId"),
        "sourceImageType": rec.get("sourceImageType"),
        "boundingBox": rec.get("boundingBox"),
        "imageRegion": rec.get("imageRegion") or rec.get("boundingBox"),
        "manualVerificationRequired": manual_req,
        "rejectedAsNoise": rejected,
        "rejectionReason": rejection_reason,
        "manualOverride": manual_override,
        "remarks": rec.get("remarks") or "",
    }

    if rejected or raw_val is None or str(raw_val).strip() == "":
        return base

    val_str = str(raw_val).strip()

    if field_key == "netQuantity":
        details = normalize_quantity(val_str)
        base["parsedDetails"] = details
        if not details.get("valid"):
            base["normalizedValue"] = None
            base["manualVerificationRequired"] = True
            base["status"] = "NEEDS_REVIEW"
            base["rejectionReason"] = details.get("reason")
        else:
            base["normalizedValue"] = details["normalizedValue"]
            base["canonicalValue"] = details["canonicalValue"]
            base["canonicalUnit"] = details["canonicalUnit"]
            base["status"] = "NEEDS_REVIEW" if manual_req else "DETECTED"
        return base

    if field_key == "mrp":
        details = normalize_mrp(val_str)
        base["parsedDetails"] = details
        if not details.get("valid"):
            base["normalizedValue"] = None
            base["manualVerificationRequired"] = True
            base["status"] = "NEEDS_REVIEW"
            base["rejectionReason"] = details.get("reason")
        else:
            base["normalizedValue"] = details["normalizedValue"]
            base["canonicalValue"] = details["amount"]
            base["canonicalUnit"] = details["canonicalUnit"]
            needs_rev = bool(manual_req or details.get("needsReview"))
            base["manualVerificationRequired"] = needs_rev
            if details.get("reason") and not base["rejectionReason"]:
                base["rejectionReason"] = details.get("reason")
            base["status"] = "NEEDS_REVIEW" if needs_rev else "DETECTED"
        return base

    if field_key == "unitSalePrice":
        details = normalize_unit_sale_price(val_str)
        base["parsedDetails"] = details
        if not details.get("valid"):
            base["normalizedValue"] = None
            base["manualVerificationRequired"] = True
            base["status"] = "NEEDS_REVIEW"
            base["rejectionReason"] = details.get("reason")
        else:
            base["normalizedValue"] = details["normalizedValue"]
            base["canonicalValue"] = details["amount"]
            base["canonicalUnit"] = details["canonicalUnit"]
            base["status"] = "NEEDS_REVIEW" if manual_req else "DETECTED"
        return base

    if field_key in ("manufactureDate", "expiryDate"):
        details = normalize_date(val_str)
        base["parsedDetails"] = details
        if not details.get("valid"):
            base["normalizedValue"] = None
            base["manualVerificationRequired"] = True
            base["status"] = "NEEDS_REVIEW"
            base["rejectionReason"] = details.get("reason")
        else:
            base["normalizedValue"] = details["normalizedValue"]
            base["canonicalUnit"] = details["canonicalUnit"]
            base["status"] = "NEEDS_REVIEW" if manual_req else "DETECTED"
        return base

    if field_key == "manufacturer":
        details = normalize_manufacturer(val_str)
        base["parsedDetails"] = details
        base["normalizedValue"] = details["normalizedValue"]
        base["status"] = "NEEDS_REVIEW" if (manual_req or not details["valid"]) else "DETECTED"
        if not details["valid"]:
            base["manualVerificationRequired"] = True
        return base

    if field_key == "consumerCare":
        details = normalize_consumer_care(val_str)
        base["parsedDetails"] = details
        base["normalizedValue"] = details["normalizedValue"]
        base["status"] = "NEEDS_REVIEW" if (manual_req or not details["valid"]) else "DETECTED"
        if not details["valid"]:
            base["manualVerificationRequired"] = True
        return base

    # productName, brand, countryOfOrigin
    base["normalizedValue"] = _clean_plain_text(val_str)
    base["status"] = "NEEDS_REVIEW" if manual_req else ("DETECTED" if base["normalizedValue"] else "NOT_DETECTED")
    return base


def normalize_extracted_data(extracted_data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Normalize all 10 declarations (plus any extra keys) preserving full evidence contract."""
    data = extracted_data or {}
    keys = list(ALL_DECLARATION_FIELDS) + [
        k for k in data.keys() if k not in ALL_DECLARATION_FIELDS and k != "rawOCRText"
    ]
    normalized: Dict[str, Any] = {}
    for k in keys:
        if k in data or k in ALL_DECLARATION_FIELDS:
            normalized[k] = normalize_declaration_field(k, data.get(k))
    # Only flag dates when their known precision proves the order impossible.
    manufacture = normalized.get("manufactureDate", {}).get("parsedDetails") or {}
    expiry = normalized.get("expiryDate", {}).get("parsedDetails") or {}
    if (manufacture.get("valid") and expiry.get("valid")
            and manufacture.get("year") and manufacture.get("month")
            and expiry.get("year") and expiry.get("month")):
        first_mfg = date(manufacture["year"], manufacture["month"], manufacture.get("day") or 1)
        last_exp = date(expiry["year"], expiry["month"],
                        expiry.get("day") or calendar.monthrange(expiry["year"], expiry["month"])[1])
        if last_exp < first_mfg:
            normalized["expiryDate"].update(status="NEEDS_REVIEW", manualVerificationRequired=True,
                                rejectionReason="expiry_before_manufacture",
                                remarks="Expiry precedes the manufacturing date — verify both dates on the label.")
    return normalized
