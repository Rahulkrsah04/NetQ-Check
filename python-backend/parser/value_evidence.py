"""Score the characters belonging to a declaration, not surrounding OCR noise.

These are observed OCR scores, not probabilities of legal compliance. Never use
a spelling guess, partially matched number/email, or a guessed unit as support.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

from .noise_guard import is_non_product_identity_line


def _score(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if math.isfinite(value) and 0 <= value <= 1:
            return float(value)
    return None


def _patterns(key: str, value: str) -> List[re.Pattern]:
    bounded = lambda p: re.compile(r"(?<![\w.])" + p + r"(?![\w.])", re.I)
    if key == "consumerCare":
        # All displayed components must be supported; never let a clear phone
        # number hide an uncertain or incomplete email address.
        parts = [p.strip() for p in value.split("|")]
        patterns = []
        for part in parts:
            if re.fullmatch(r"[a-z0-9._%+-]{2,}@[a-z0-9.-]+\.[a-z]{2,}", part, re.I):
                patterns.append(re.compile(r"(?<![a-z0-9._%+@-])" + re.escape(part) +
                                           r"(?![a-z0-9_%+@-]|\.[a-z0-9])", re.I))
            elif re.fullmatch(r"\+?[\d ()-]{7,20}", part):
                digits = re.sub(r"\D", "", part)
                if len(digits) < 7:
                    return []
                patterns.append(re.compile(r"(?<!\d)" + r"[\s()-]*".join(digits) + r"(?![\s()-]*\d)"))
            else:
                return []
        return patterns
    if key in ("manufactureDate", "expiryDate"):
        dm = re.fullmatch(r"(\d{2})[./-](\d{2})[./-](\d{2}|\d{4})", value)
        if dm:
            return [bounded(r"[./-]".join(map(re.escape, dm.groups())))]
    if key == "netQuantity":
        qm = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([a-zA-Z]+)", value)
        if qm:
            amount, unit = qm.groups()
            units = {"g": r"g|gm|gms|grams?", "l": r"l|ltr|ltrs|litres?|liters?",
                     "pcs": r"pcs?|pieces?|nos|units?"}
            return [bounded(re.escape(amount) + r"\s*(?:" + units.get(unit.lower(), re.escape(unit)) + r")")]
    if key == "mrp":
        # Match the exact amount with a currency or MRP anchor. Do not match
        # 55 inside 155, 55.50, a phone number or a separate unit sale price.
        pm = re.fullmatch(r"(?:₹|rs\.?|inr)\s*([\d,]+)(?:\.(\d{1,2}))?", value, re.I)
        if pm:
            whole, fraction = pm.groups()
            amount = re.escape(whole)
            if fraction is not None:
                amount += r"\s*\.\s*" + re.escape(fraction)
                if fraction == "00":
                    amount = r"(?:" + amount + "|" + re.escape(whole) + r"(?!\s*\.\s*\d))"
            else:
                amount += r"(?!\s*\.\s*\d)"
            return [bounded(r"(?:₹|rs\.?|inr|m\.?\s*r\.?\s*p\.?\s*[:\-]?)\s*" + amount)]
    # Literal full text with whitespace normalization; no fuzzy matching.
    if not value.strip():
        return []
    return [bounded(r"\s+".join(re.escape(p) for p in value.split()))]


def _span_score(line: Dict[str, Any], start: int, end: int) -> Optional[float]:
    """Use exact word scores if attached to this reading, otherwise line score."""
    words = line.get("wordEvidence")
    if not isinstance(words, list) or not words:
        return _score(line.get("confidence"))
    if any(not isinstance(w, dict) or not isinstance(w.get("text"), str) for w in words):
        return None
    text = " ".join(w["text"] for w in words)
    if text != str(line.get("text") or "").strip():
        return None
    matched = []
    offset = 0
    for word in words:
        token = word["text"]
        stop = offset + len(token)
        if offset < end and stop > start and any(c.isalnum() for c in token):
            conf = _score(word.get("confidence"))
            if conf is None:
                return None
            matched.append(conf)
        offset = stop + 1
    # A very clear neighbouring word must not compensate for an uncertain digit.
    return min(matched) if matched else None


def exact_value_support(key: str, value: str, lines: Optional[List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    patterns = _patterns(key, str(value or "").strip())
    if not patterns or not lines:
        return None
    supports = []
    for pattern in patterns:
        matches = []
        for row in lines:
            if not isinstance(row, dict):
                continue
            readings = [row] + [r for r in row.get("alternateReadings", []) if isinstance(r, dict)]
            for reading in readings:
                text = str(reading.get("text") or "").strip()
                if key in ("productName", "brand") and is_non_product_identity_line(text):
                    continue
                if key == "mrp" and re.search(r"\b(?:selling\s*price|offer|save|discount)\b", text, re.I):
                    continue
                for match in pattern.finditer(text):
                    conf = _span_score(reading, match.start(), match.end())
                    if conf is not None:
                        matches.append({"confidence": conf, "text": match.group(0)})
        if not matches:
            return None
        supports.append(max(matches, key=lambda m: m["confidence"]))
    return {"confidence": min(m["confidence"] for m in supports),
            "matchedText": [m["text"] for m in supports]}
