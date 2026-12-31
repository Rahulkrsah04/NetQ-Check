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


def collect_identity_lines(lines: Optional[List[Dict[str, Any]]], original_title: str = "") -> List[Dict[str, Any]]:
    """Keep only real OCR lines relevant to brand/commodity corroboration."""
    original_pieces = {_words(part) for part in str(original_title or "").splitlines() if part.strip()}
    evidence = []
    for idx, line in enumerate(lines or []):
        if not isinstance(line, dict) or not _line_conf(line):
            continue
        text = str(line.get("text") or "").strip()
        if not text or is_non_product_identity_line(text):
            continue
        if not (RECOGNIZED_BRAND_RE.search(text) or COMMODITY_KEYWORD_RE.search(text) or _words(text) in original_pieces):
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


def _edit_distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        nxt = [i]
        for j, cb in enumerate(b, 1):
            nxt.append(min(nxt[-1] + 1, row[j] + 1, row[j - 1] + (ca != cb)))
        row = nxt
    return row[-1]


def _component_title_support(winner, label_evidence, other_labels):
    """Score the two independently evidenced components instead of averaging a
    weak logo read with a strong commodity line. Repaired text requires a
    separate matching commodity reading; never invent a missing title.
    """
    title = str(winner.get("value") or "")
    recognized = RECOGNIZED_BRAND_RE.match(title)
    parts = str(winner.get("originalValue") or "").splitlines()
    if not recognized or len(parts) != 2:
        return None
    brand = _words(recognized.group(0))
    commodity = _words(title)[len(brand):].strip()
    if _words(parts[0]) != brand or not COMMODITY_KEYWORD_RE.search(commodity):
        return None
    direct = _words(parts[1]) == commodity
    # This is the same narrowly scoped correction already used by the title
    # extractor. Never infer a different commodity or use fuzzy brand spelling.
    repaired = _words(re.sub(r"\b(soya|soy)\s*[iIl]?([cg])hunks\b", r"\1 Chunks", parts[1], flags=re.IGNORECASE)) == commodity
    if not direct and not repaired:
        return None

    front = next((e for e in label_evidence if e.get("sourceImageId") == winner.get("sourceImageId")), None)
    if not front:
        return None
    commodity_lines = [row for row in front["lines"] if _words(row["text"]) == _words(parts[1]) and row["confidence"] >= (.78 if not direct else .75)]
    brand_lines = [row for row in front["lines"] if _words(row["text"]) == brand]
    commodity_lines = [row for row in commodity_lines if any(_nearby(b, row) for b in brand_lines)]
    if not commodity_lines:
        return None
    direct_commodity = max(commodity_lines, key=lambda row: row["confidence"])

    supports = []
    for evidence in other_labels:
        bs = _independent_identity_support(recognized.group(0), "brand", evidence["lines"])
        if not bs or bs["confidence"] < .85:
            continue
        c_support = None
        if not direct:
            # A two-word corrected commodity needs its exact final word and
            # a closely matching first word in another printed-label OCR line.
            # E.g., partial OCR of the first word may corroborate an existing
            # deterministic repair, but another product variant may not.
            tokens = commodity.split()
            if len(tokens) != 2:
                continue
            for line in evidence["lines"]:
                words = _words(line["text"]).split()
                if line["confidence"] < .35:
                    continue
                if re.search(r"\b(?:mini|other|variants?|also|available|try|granules)\b", _words(line["text"])) and not re.search(r"\b(?:mini|granules)\b", commodity):
                    continue
                for a, b in zip(words, words[1:]):
                    if b == tokens[1] and len(a) >= 3 and _edit_distance(a, tokens[0]) <= 2:
                        if c_support is None or line["confidence"] > c_support["confidence"]:
                            c_support = line
            if not c_support:
                continue
        score = round(min(.88, bs["confidence"], direct_commodity["confidence"] - (0.03 if not direct else 0)), 4)
        if score >= .75:
            supports.append({
                "confidence": score, "supportingConfidence": bs["confidence"],
                "sourceImageId": evidence["sourceImageId"], "sourceImageType": evidence["sourceImageType"],
                "text": bs["text"] + ("\n" + c_support["text"] if c_support else ""),
                "commodityLineConfidence": direct_commodity["confidence"],
            })
    return max(supports, key=lambda item: item["confidence"], default=None)


def corroborate_identity(key: str, winner: Dict[str, Any], label_evidence: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Promote a plausible front-label value only if a different photographed label confirms it."""
    if key not in ("productName", "brand") or "front" not in str(winner.get("sourceImageType") or "").lower():
        return winner
    original_conf = float(winner.get("confidence") or 0)
    threshold = .40 if key == "productName" else .01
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
    other_labels = []
    for evidence in label_evidence:
        if evidence.get("sourceImageId") == winner.get("sourceImageId"):
            continue
        side = str(evidence.get("sourceImageType") or "").lower()
        if not any(name in side for name in ("back", "side", "top", "bottom")):
            continue
        other_labels.append(evidence)
        support = _independent_identity_support(value, key, evidence["lines"])
        min_support = .85 if key == "brand" and original_conf < .20 else .35
        if support and support["confidence"] >= min_support:
            supports.append({**support, "sourceImageId": evidence["sourceImageId"], "sourceImageType": evidence["sourceImageType"]})
    support = max(supports, key=lambda item: item["confidence"], default=None)
    # Bounded corroboration score; choose only one independent supporting region
    # rather than repeatedly increasing confidence for duplicate OCR passes.
    confidence = round(min(.90, original_conf + (1 - original_conf) * support["confidence"]), 4) if support else original_conf
    method = "cross_label_identity_match"
    if key == "productName" and confidence < .75:
        component = _component_title_support(winner, label_evidence, other_labels)
        if component:
            confidence = component["confidence"]
            support = {**component, "confidence": component["supportingConfidence"]}
            method = "cross_label_title_components"
    if not support or confidence < .75 or assess_declaration_value_quality(key, value, confidence)["needsReview"]:
        return winner
    return {
        **winner,
        "confidence": confidence,
        "status": "DETECTED",
        "manualVerificationRequired": False,
        "remarks": "Extracted from label — corroborated by a separate label image",
        "confidenceEvidence": {
            "method": method,
            "originalConfidence": original_conf,
            "supportingConfidence": round(support["confidence"], 4),
            "supportingSourceImageId": support["sourceImageId"],
            "supportingSourceImageType": support["sourceImageType"],
            "supportingText": support["text"],
            **({"commodityLineConfidence": support["commodityLineConfidence"]} if "commodityLineConfidence" in support else {}),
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
