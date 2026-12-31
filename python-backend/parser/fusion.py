"""
Multi-image declaration fusion & conflict detection for NetQ Check (Phase 10C).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from .declaration_parser import ALL_DECLARATION_FIELDS
from .confidence_evidence import corroborate_identity
from .noise_guard import assess_declaration_value_quality, safe_parse_float

CONFLICT_CHECK_FIELDS = {
    "mrp",
    "netQuantity",
    "countryOfOrigin",
    "manufactureDate",
    "expiryDate",
    "unitSalePrice",
}


def normalize_for_equivalence(val: Any) -> str:
    """Standardize currency, SI quantities, and dates for multi-image equivalence comparison."""
    if val is None:
        return ""
    text = str(val).strip().lower()

    if re.search(r"rs\.?|₹|inr", text, re.IGNORECASE):
        pm = re.search(r"(?:rs\.?|₹|inr)?\s*([\d,]+(?:\.\d+)?)", text, re.IGNORECASE)
        num = safe_parse_float(pm.group(1)) if pm else None
        if num is not None:
            return f"CURRENCY_{num:.2f}"

    qm = re.search(r"([\d.]+)\s*(kg|g|gm|gram|grams|ml|l|ltr|litre|liter|mg|pcs|pieces)\b", text, re.IGNORECASE)
    amt = safe_parse_float(qm.group(1)) if qm else None
    if qm and amt is not None:
        unit = qm.group(2).lower()
        if unit == "kg":
            return f"QTY_{amt * 1000.0:.1f}_G"
        if unit in ("g", "gm", "gram", "grams"):
            return f"QTY_{amt:.1f}_G"
        if unit in ("l", "ltr", "litre", "liter"):
            return f"QTY_{amt * 1000.0:.1f}_ML"
        if unit == "ml":
            return f"QTY_{amt:.1f}_ML"
        if unit in ("pcs", "pieces"):
            return f"QTY_{amt}_PCS"

    dm = re.match(r"^(\d{1,2})[\/.\-](\d{2,4})(?:[\/.\-](\d{2,4}))?$", text)
    if dm:
        if dm.group(3):
            return f"DATE_{dm.group(1).zfill(2)}_{dm.group(2).zfill(2)}_{dm.group(3)}"
        return f"DATE_{dm.group(1).zfill(2)}_{dm.group(2)}"

    return re.sub(r"[^a-z0-9]", "", text)


def fuse_multi_image_declarations(image_results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Merge parsed declarations across multiple label images (e.g. Front + Back),
    detecting statutory conflicts while preserving source attribution, bounding boxes,
    rejected candidates, and manual-verification flags.
    """
    if not image_results:
        return {"unifiedData": {}, "conflicts": [], "hasConflicts": False, "rejectedCandidates": []}

    unified_data: Dict[str, Any] = {}
    conflicts: List[Dict[str, Any]] = []
    field_sources: Dict[str, List[Dict[str, Any]]] = {}
    not_detected_meta: Dict[str, Dict[str, Any]] = {}
    rejected_candidates: List[Dict[str, Any]] = []
    label_evidence: List[Dict[str, Any]] = []

    for scan in image_results:
        image_id = scan.get("sourceImageId") or scan.get("imageId") or "IMG-01"
        image_type = scan.get("sourceImageType") or scan.get("imageType") or "Front Label"
        extracted = scan.get("extractedData") or scan
        identity_lines = (extracted.get("productName") or {}).get("identityEvidence") or []
        if identity_lines:
            label_evidence.append({
                "sourceImageId": image_id,
                "sourceImageType": image_type,
                "lines": identity_lines,
            })

        for key in ALL_DECLARATION_FIELDS:
            field_obj = extracted.get(key)
            if not isinstance(field_obj, dict):
                continue
            val = field_obj.get("value")
            if not val:
                if field_obj.get("rejectedAsNoise"):
                    rejected_candidates.append(
                        {
                            "field": key,
                            "originalValue": field_obj.get("originalValue"),
                            "reason": field_obj.get("rejectionReason"),
                            "sourceImageId": image_id,
                            "sourceImageType": image_type,
                        }
                    )
                prev = not_detected_meta.get(key)
                if not prev or (not prev.get("manualVerificationRequired") and field_obj.get("manualVerificationRequired")):
                    not_detected_meta[key] = dict(field_obj)
                continue

            conf = float(field_obj.get("confidence") or 0.0)
            q = assess_declaration_value_quality(key, val, conf)
            if not q["isValid"]:
                rejected_candidates.append(
                    {
                        "field": key,
                        "originalValue": field_obj.get("originalValue") or val,
                        "reason": q["reason"],
                        "sourceImageId": image_id,
                        "sourceImageType": image_type,
                    }
                )
                continue

            field_sources.setdefault(key, []).append(
                {
                    **field_obj,
                    "sourceImageId": field_obj.get("sourceImageId") or image_id,
                    "sourceImageType": field_obj.get("sourceImageType") or image_type,
                    "normalizedToken": normalize_for_equivalence(val),
                    "manualVerificationRequired": bool(field_obj.get("manualVerificationRequired") or q["needsReview"]),
                }
            )

    for key in ALL_DECLARATION_FIELDS:
        candidates = field_sources.get(key, [])
        if not candidates:
            unified_data[key] = not_detected_meta.get(
                key,
                {
                    "value": None,
                    "originalValue": None,
                    "confidence": 0.0,
                    "status": "NOT_DETECTED",
                    "sourceImageId": None,
                    "sourceImageType": None,
                    "boundingBox": None,
                    "imageRegion": None,
                    "manualVerificationRequired": False,
                    "rejectedAsNoise": False,
                    "rejectionReason": None,
                    "remarks": "Not detected in any uploaded image",
                },
            )
            continue

        # Corroborate before ranking: a low-confidence front brand can then
        # beat a weaker back-label candidate without changing the extracted text.
        if key in ("productName", "brand"):
            candidates = [corroborate_identity(key, c, label_evidence) for c in candidates]

        # Prefer Back Label for statutory details & higher confidence
        def rank_candidate(c: Dict[str, Any]) -> tuple:
            label_type = (c.get("sourceImageType") or "").lower()
            is_back = int("back" in label_type)
            no_review = 0 if c.get("manualVerificationRequired") else 1
            confidence = round(float(c.get("confidence") or 0.0), 4)
            if key in ("productName", "brand"):
                return (no_review, int("front" in label_type and confidence >= .50), confidence)
            return (no_review, confidence, is_back)

        ranked = sorted(candidates, key=rank_candidate, reverse=True)
        winner = dict(ranked[0])
        winner.pop("normalizedToken", None)

        unique_tokens = {c["normalizedToken"] for c in candidates if c.get("normalizedToken")}
        if key in CONFLICT_CHECK_FIELDS and len(unique_tokens) > 1:
            winner["conflictDetected"] = True
            winner["manualVerificationRequired"] = True
            winner["status"] = "NEEDS_REVIEW"
            conflicts.append(
                {
                    "field": key,
                    "values": [
                        {
                            "value": c.get("value"),
                            "sourceImageId": c.get("sourceImageId"),
                            "sourceImageType": c.get("sourceImageType"),
                            "confidence": c.get("confidence"),
                        }
                        for c in candidates
                    ],
                }
            )
        else:
            winner["conflictDetected"] = False

        winner.pop("identityEvidence", None)
        unified_data[key] = winner

    # Identity excerpts are internal corroboration candidates, not declarations.
    if "productName" in unified_data:
        unified_data["productName"].pop("identityEvidence", None)

    return {
        "unifiedData": unified_data,
        "conflicts": conflicts,
        "hasConflicts": len(conflicts) > 0,
        "rejectedCandidates": rejected_candidates,
    }
