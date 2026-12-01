"""
Manufacturer address & Consumer Care contact normalizers (Phase 10D).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]{2,}@[a-zA-Z0-9.-]{2,}\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(r"(?:1[89]00[-\s]?\d{3,4}[-\s]?\d{3,4})|(?:\+91[-\s]?)?[6-9]\d{9}")
PIN_RE = re.compile(r"\b(\d{3})\s?(\d{3})\b")


def normalize_manufacturer(raw_value: Optional[str]) -> Dict[str, Any]:
    """
    Normalize whitespace and trailing punctuation while preserving original company names
    and addresses. Extracts Indian 6-digit PIN code if present without fabricating fields.
    """
    if raw_value is None:
        return {"valid": False, "rawValue": None, "normalizedValue": None, "pinCode": None}

    text = str(raw_value).strip()
    if not text:
        return {"valid": False, "rawValue": None, "normalizedValue": None, "pinCode": None}

    cleaned = re.sub(r"\s+", " ", text)
    cleaned = re.sub(r"\s*,\s*,+", ",", cleaned)
    cleaned = re.sub(r"[,;\s]+$", "", cleaned).strip()

    pin_m = PIN_RE.search(cleaned)
    pin_code = f"{pin_m.group(1)}{pin_m.group(2)}" if pin_m else None

    return {
        "valid": bool(re.search(r"[a-zA-Z]{3,}", cleaned)),
        "rawValue": text,
        "normalizedValue": cleaned or None,
        "pinCode": pin_code,
    }


def normalize_consumer_care(raw_value: Optional[str]) -> Dict[str, Any]:
    """
    Structure email addresses and Indian helpline/phone numbers from Consumer Care text
    without fabricating missing contact details.
    """
    if raw_value is None:
        return {"valid": False, "rawValue": None, "normalizedValue": None, "emails": [], "phones": []}

    text = str(raw_value).strip()
    if not text:
        return {"valid": False, "rawValue": None, "normalizedValue": None, "emails": [], "phones": []}

    emails = sorted({m.group(0).lower() for m in EMAIL_RE.finditer(text)})
    phones = []
    for m in PHONE_RE.finditer(text):
        p = re.sub(r"\s+", "-", m.group(0).strip())
        if p not in phones:
            phones.append(p)

    parts = []
    if phones:
        parts.extend(phones)
    if emails:
        parts.extend(emails)

    cleaned_fallback = re.sub(r"\s+", " ", text).strip()
    normalized_val = " | ".join(parts) if parts else cleaned_fallback
    partial_email = ("@" in text) and (len(emails) == 0)

    return {
        "valid": bool(emails or phones or (not partial_email and re.search(r"[a-zA-Z]{3,}", cleaned_fallback))),
        "rawValue": text,
        "normalizedValue": normalized_val,
        "emails": emails,
        "phones": phones,
        "phone": phones[0] if phones else None,
        "email": emails[0] if emails else None,
        "partialEmail": partial_email,
    }
