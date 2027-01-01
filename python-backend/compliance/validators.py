"""
Reusable Legal Metrology validators mirroring JS reusableValidators.js (Phase 10F).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional


def validate_presence(raw_value: Optional[str]) -> Dict[str, Any]:
    if raw_value is None or str(raw_value).strip() == "":
        return {"isValid": False, "reason": "Declaration is missing or empty"}
    return {"isValid": True, "reason": "Declaration present"}


def validate_mrp(raw_value: Optional[str], parsed_details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    pres = validate_presence(raw_value)
    if not pres["isValid"]:
        return pres

    text = str(raw_value)
    details = parsed_details or {}
    if details.get("valid") is False:
        return {"isValid": False, "reason": "MRP amount or currency format is invalid"}
    has_amount = (details.get("amount") is not None) or bool(re.search(r"\d+", text))
    has_currency = bool(re.search(r"₹|rs\.?|inr", text, re.IGNORECASE)) or bool(details.get("hasCurrencySymbol"))
    has_tax_clause = bool(
        re.search(r"inclusive of all taxes|incl\.? of all taxes|incl\.? taxes", text, re.IGNORECASE)
    ) or bool(details.get("hasTaxClause"))

    if not has_amount:
        return {"isValid": False, "reason": "MRP numeric value not detected"}
    if not has_currency:
        return {"isValid": False, "reason": "MRP currency symbol (₹ or Rs.) missing"}
    if not has_tax_clause:
        return {
            "isValid": True,
            "isWarning": True,
            "reason": 'MRP present with currency symbol; tax clause ("inclusive of all taxes") recommended under Rule 6(1)(e)',
        }
    return {"isValid": True, "reason": "MRP declared in standard format inclusive of all taxes"}


def validate_usp(raw_value: Optional[str], parsed_details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    pres = validate_presence(raw_value)
    if not pres["isValid"]:
        return pres

    text = str(raw_value)
    details = parsed_details or {}
    if details.get("valid") is False:
        return {"isValid": False, "reason": "Unit Sale Price amount or per-unit format is invalid"}
    has_rate = (details.get("amount") is not None) or bool(re.search(r"\d+", text))
    has_currency = bool(re.search(r"₹|rs\.?|inr", text, re.IGNORECASE))
    if not has_rate:
        return {"isValid": False, "reason": "Unit Sale Price numeric rate not detected"}
    if not has_currency:
        return {"isValid": False, "reason": "Unit Sale Price currency symbol missing"}
    return {"isValid": True, "reason": "Unit Sale Price declared in standard rate format"}


def validate_quantity(raw_value: Optional[str], parsed_details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    pres = validate_presence(raw_value)
    if not pres["isValid"]:
        return pres

    text = str(raw_value)
    details = parsed_details or {}
    if details.get("valid") is False:
        return {"isValid": False, "reason": "Net quantity is invalid or non-positive"}
    if details.get("valid"):
        return {"isValid": True, "reason": "Net quantity declared in standard SI units"}
    match = details.get("canonicalUnit") or re.search(
        r"(\d+(?:\.\d+)?)\s*(kg|g|gm|ml|l|ltr|litre|liter|mg|pcs|pieces|nos|units)",
        text,
        re.IGNORECASE,
    )
    if not match:
        return {"isValid": False, "reason": "Net quantity does not use standard SI units (g, kg, ml, L, or pcs)"}
    return {"isValid": True, "reason": "Net quantity declared in standard SI units"}


def validate_date(raw_value: Optional[str], parsed_details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    pres = validate_presence(raw_value)
    if not pres["isValid"]:
        return pres

    text = str(raw_value)
    details = parsed_details or {}
    has_parsed = bool(details.get("month") and details.get("year") and details.get("valid", True))
    has_pattern = bool(
        re.search(r"(?:\d{2}[\/.\-]\d{2,4})|(?:\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s*[\/\-\s]?\s*\d{2,4}\b)", text, re.IGNORECASE)
    )
    if details.get("valid") is False or (not has_parsed and not has_pattern):
        return {
            "isValid": False,
            "reason": "Date declaration format invalid. Standard MM/YYYY or MMM/YY required under Rule 6(1)(d)",
        }
    return {"isValid": True, "reason": "Date declared in valid MM/YYYY format"}


def validate_text(raw_value: Optional[str], patterns: Optional[List[str]] = None) -> Dict[str, Any]:
    pres = validate_presence(raw_value)
    if not pres["isValid"]:
        return pres
    if not patterns:
        return {"isValid": True, "reason": "Declaration present"}
    text = str(raw_value)
    if not any(re.search(p, text, re.IGNORECASE) for p in patterns):
        return {
            "isValid": True,
            "isWarning": True,
            "reason": "Declaration detected but format may vary from recommended standard pattern",
        }
    return {"isValid": True, "reason": "Declaration matches expected legal text pattern"}


def validate_phone(raw_value: Optional[str], parsed_details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    pres = validate_presence(raw_value)
    if not pres["isValid"]:
        return pres

    text = str(raw_value).strip()
    details = parsed_details or {}
    if details.get("phone") or details.get("email"):
        return {"isValid": True, "reason": "Consumer care contact helpline number detected"}
    if re.search(r"[a-zA-Z0-9._%+-]{2,}@[a-zA-Z0-9.-]{2,}\.[a-zA-Z]{2,}", text):
        return {"isValid": True, "reason": "Consumer care contact helpline number detected"}

    clean = re.sub(r"[\s\-().:/]", "", text)
    if (
        re.match(r"^1[89]\d{2}\d{6,7}$", clean)
        or re.match(r"^(?:\+?91|0)?[6-9]\d{9}$", clean)
        or re.match(r"^0\d{9,10}$", clean)
        or re.match(r"^1[89]00[xX\d]{6,7}$", clean, re.IGNORECASE)
        or re.search(r"(?:1[89]00|1860)(?:[-\s.]?\d){6,7}\b", text)
        or re.search(r"(?:\+?91[-\s.]?|0)?[6-9](?:[-\s.]?\d){9}\b", text)
        or re.search(r"\b0\d{2,4}[-\s.]\d{6,8}\b", text)
        or re.search(r"(?:1[89]00|1860)[-\s.]?(?:[xX\d][-\s.]?){6,7}\b", text, re.IGNORECASE)
    ):
        return {"isValid": True, "reason": "Consumer care contact helpline number detected"}

    if "@" in text:
        return {
            "isValid": False,
            "reason": "Consumer care contact incomplete: partial or malformed email address without helpline number",
        }
    return {"isValid": False, "reason": "Consumer care helpline phone number / toll-free 1800 number not detected"}


def validate_address(raw_value: Optional[str], parsed_details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    pres = validate_presence(raw_value)
    if not pres["isValid"]:
        return pres

    text = str(raw_value)
    details = parsed_details or {}
    has_pin = bool(details.get("pinCode") or re.search(r"\b\d{3}\s?\d{3}\b", text))
    if not has_pin:
        return {
            "isValid": True,
            "isWarning": True,
            "reason": "Manufacturer address detected; PIN code recommended for full address compliance",
        }
    return {"isValid": True, "reason": "Manufacturer address with PIN code detected"}


def validate_manual_review(_raw_value: Optional[str] = None) -> Dict[str, Any]:
    return {
        "isValid": True,
        "isManualReview": True,
        "reason": "Requires physical gauge measurement by Legal Metrology inspection officer",
    }
