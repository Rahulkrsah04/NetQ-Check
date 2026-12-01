"""
Bounding-box evidence resolution and structured declaration record builder
for NetQ Check Python Parser (Phase 10C).
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Pattern, Union

Matcher = Union[Pattern[str], Callable[[str], bool], str]


def resolve_field_bbox(
    lines: Optional[List[Dict[str, Any]]],
    matcher: Matcher,
    multi_line: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Resolve a union normalized bounding box (0..100%) across Phase 10B.3 OCR lines
    whose coordinates are already anchored to the original image dimensions.
    """
    if not lines:
        return None

    matched_boxes: List[Dict[str, float]] = []
    for line in lines:
        if not isinstance(line, dict):
            continue
        bbox = line.get("bbox")
        text = (line.get("text") or "").strip()
        if not bbox or not text:
            continue

        is_match = False
        if callable(matcher):
            is_match = bool(matcher(text))
        elif hasattr(matcher, "search"):
            is_match = bool(matcher.search(text))
        elif isinstance(matcher, str) and matcher.strip():
            is_match = matcher.lower() in text.lower()

        if is_match:
            matched_boxes.append(bbox)
            if not multi_line:
                break

    if not matched_boxes:
        return None

    min_x = min(float(b.get("x", 0.0)) for b in matched_boxes)
    min_y = min(float(b.get("y", 0.0)) for b in matched_boxes)
    max_x = max(float(b.get("x", 0.0)) + float(b.get("width", 0.0)) for b in matched_boxes)
    max_y = max(float(b.get("y", 0.0)) + float(b.get("height", 0.0)) for b in matched_boxes)

    width = round(max(0.0, min(100.0 - min_x, max_x - min_x)), 2)
    height = round(max(0.0, min(100.0 - min_y, max_y - min_y)), 2)
    if width <= 0 or height <= 0:
        return None

    return {
        "x": round(max(0.0, min_x), 2),
        "y": round(max(0.0, min_y), 2),
        "width": width,
        "height": height,
        "isRealCoordinate": True,
        "matchedLineCount": len(matched_boxes),
    }


def build_declaration_record(
    *,
    value: Optional[str],
    original_value: Optional[str],
    confidence: float,
    source_image_id: str,
    source_image_type: str,
    bounding_box: Optional[Dict[str, Any]],
    manual_verification_required: bool = False,
    rejected_as_noise: bool = False,
    rejection_reason: Optional[str] = None,
    remarks: str = "",
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build a standardized declaration record preserving full evidence and manual-review state."""
    if rejected_as_noise:
        status = "REJECTED_NOISE"
    elif value is None:
        status = "NEEDS_REVIEW" if manual_verification_required else "NOT_DETECTED"
    elif manual_verification_required:
        status = "NEEDS_REVIEW"
    else:
        status = "DETECTED"

    record: Dict[str, Any] = {
        "value": value,
        "originalValue": original_value,
        "confidence": round(float(confidence or 0.0), 4),
        "status": status,
        "sourceImageId": source_image_id,
        "sourceImageType": source_image_type,
        "boundingBox": bounding_box,
        "imageRegion": bounding_box,
        "manualVerificationRequired": bool(manual_verification_required),
        "rejectedAsNoise": bool(rejected_as_noise),
        "rejectionReason": rejection_reason,
        "remarks": remarks,
    }
    if extra:
        record.update(extra)
    return record
