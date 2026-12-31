"""Conservative declaration confidence adjustments using observed label evidence.

Scores are heuristic evidence scores, not calibrated probabilities. Preserve the
original OCR/parser score and require actual independent support before promoting
a weak front-label identity or a clearly labelled calendar date.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Optional

from .field_extractors import COMMODITY_KEYWORD_RE, RECOGNIZED_BRAND_RE
from .noise_guard import assess_declaration_value_quality, is_non_product_identity_line


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _contains(haystack: str, phrase: str) -> bool:
    return bool(phrase and f" {phrase} " in f" {haystack} ")


def _line_conf(line: Dict[str, Any]) -> float:
    value = line.get("confidence")
    return float(value) if isinstance(value, (int, float)) and 0 < value <= 1 else 0.0


def collect_identity_lines(lines: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Keep only real OCR lines relevant to brand/commodity corroboration."""
    evidence = []
    for idx, line in enumerate(lines or []):
        if not isinstance(line, dict) or not _line_conf(line):
            continue
        text = str(line.get("text") or "").strip()
        if not text or is_non_product_identity_line(text):
            continue
        if not (RECOGNIZED_BRAND_RE.search(text) or COMMODITY_KEYWORD_RE.search(text)):
            continue
        evidence.append({"index": idx, "text": text, "confidence": _line_conf(line), "bbox": line.get("bbox")})
    return evidence


def _nearby(first: Dict[str, Any], second: Dict[str, Any]) -> bool:
    """Require consecutive or near-consecutive lines in the same physical region."""
    if not 0 < second["index"] - first["index"] <= 2:
        return False
    a, b = first.get("bbox"), second.get("bbox")
    if not isinstance(a, dict) or not isinstance(b, dict):
        # Without coordinates, only immediately adjacent lines are usable.
        return second["index"] - first["index"] == 1
    try:
        left_a, left_b = float(a["x"]), float(b["x"])
        right_a, right_b = left_a + float(a["width"]), left_b + float(b["width"])
        return min(right_a, right_b) >= max(left_a, left_b) and abs(float(a["y"]) - float(b["y"])) <= 12
    except (KeyError, TypeError, ValueError):
        return False


def _independent_identity_support(value: str, key: str, lines: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    target = _words(value)
    known = RECOGNIZED_BRAND_RE.match(value.strip())
    if not known:
        return None
    brand = _words(known.group(0))
    if key == "brand" and brand != target:
        return None
    commodity = target[len(brand):].strip()
    if key == "productName" and (not commodity or not COMMODITY_KEYWORD_RE.search(commodity)):
        return None

    matches = []
    for row in lines:
        normalized = _words(row["text"])
        if key == "brand":
            if normalized == brand:
                matches.append({"confidence": row["confidence"], "text": row["text"]})
            elif _contains(normalized, brand) and len(normalized.split()) <= 4:
                # Whole exact token, not a partial brand guess or an address.
                matches.append({"confidence": row["confidence"], "text": row["text"]})
        elif _contains(normalized, target):
            matches.append({"confidence": row["confidence"], "text": row["text"]})
        elif _contains(normalized, brand):
            for other in lines:
                if not _nearby(row, other):
                    continue
                other_text = _words(other["text"])
                if _contains(other_text, commodity) and min(row["confidence"], other["confidence"]) >= .35:
                    # Do not mistake explicit variant names for the title.
                    if re.search(r"\b(?:mini|other|variants?|also|available|try|granules)\b", other_text) and not re.search(r"\b(?:mini|granules)\b", commodity):
                        continue
                    matches.append({
                        "confidence": (row["confidence"] + other["confidence"]) / 2,
                        "text": row["text"] + "\n" + other["text"],
                    })
    return max(matches, key=lambda item: item["confidence"], default=None)


def corroborate_identity(key: str, winner: Dict[str, Any], label_evidence: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Promote a plausible front-label value only if a different photographed label confirms it."""
    if key not in ("productName", "brand") or "front" not in str(winner.get("sourceImageType") or "").lower():
        return winner
    original_conf = float(winner.get("confidence") or 0)
    threshold = .45 if key == "productName" else .20
    if not threshold <= original_conf < .75 or winner.get("rejectedAsNoise") or winner.get("conflictDetected"):
        return winner
    value = str(winner.get("value") or "")
    if not value or not assess_declaration_value_quality(key, value, original_conf)["isValid"]:
        return winner
    known = RECOGNIZED_BRAND_RE.match(value)
    original = _words(str(winner.get("originalValue") or ""))
    if not known or not _contains(original, _words(known.group(0))):
        return winner

    supports = []
    for evidence in label_evidence:
        if evidence.get("sourceImageId") == winner.get("sourceImageId"):
            continue
        side = str(evidence.get("sourceImageType") or "").lower()
        if not any(name in side for name in ("back", "side", "top", "bottom")):
            continue
        support = _independent_identity_support(value, key, evidence["lines"])
        if support and support["confidence"] >= .35:
            supports.append({**support, "sourceImageId": evidence["sourceImageId"], "sourceImageType": evidence["sourceImageType"]})
    support = max(supports, key=lambda item: item["confidence"], default=None)
    if not support:
        return winner

    # Bounded corroboration score; choose only one independent supporting region
    # rather than repeatedly increasing confidence for duplicate OCR passes.
    confidence = round(min(.90, original_conf + (1 - original_conf) * support["confidence"]), 4)
    if confidence < .75 or assess_declaration_value_quality(key, value, confidence)["needsReview"]:
        return winner
    return {
        **winner,
        "confidence": confidence,
        "status": "DETECTED",
        "manualVerificationRequired": False,
        "remarks": "Extracted from label — corroborated by a separate label image",
        "confidenceEvidence": {
            "method": "cross_label_identity_match",
            "originalConfidence": original_conf,
            "supportingConfidence": round(support["confidence"], 4),
            "supportingSourceImageId": support["sourceImageId"],
            "supportingSourceImageType": support["sourceImageType"],
            "supportingText": support["text"],
        },
    }


def _calendar_day(value: str) -> Optional[date]:
    match = re.fullmatch(r"(\d{2})[./-](\d{2})[./-](\d{2}|\d{4})", str(value or "").strip())
    if not match:
        return None
    dd, mm, yy = map(int, match.groups())
    if len(match[3]) == 2:
        yy += 2000
    try:
        return date(yy, mm, dd)
    except ValueError:
        return None


def expiry_context_strength(expiry: Dict[str, Any], manufacture: Dict[str, Any]) -> float:
    """Valid, explicitly anchored or uniquely paired printed day-level dates only."""
    expires = _calendar_day(expiry.get("value"))
    made = _calendar_day(manufacture.get("value"))
    if not expires or expiry.get("uncertainCorrection") or expiry.get("manualVerificationRequired"):
        return 0.0
    if made and made >= expires:
        return 0.0
    kind = expiry.get("dateEvidence")
    if kind == "explicit_label" or (kind == "unique_delimited_pair" and made and made < expires and not manufacture.get("uncertainCorrection")):
        return .40
    return 0.0
