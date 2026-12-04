"""
Controlled orientation detection, readability scoring, and coordinate un-rotation
for NetQ Check Python OCR Engine (Phase 10B.3).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import pytesseract
from PIL import Image
from pytesseract import Output

VALID_ROTATIONS = (0, 90, 180, 270)
OSD_MIN_CONFIDENCE = 2.0
EARLY_EXIT_READABILITY_SCORE = 100.0
MIN_ROTATION_SCORE_DELTA = 12.0
MIN_ROTATION_SCORE_RATIO = 1.35
LOW_BASELINE_SCORE_THRESHOLD = 10.0
MIN_LOW_BASELINE_WINNER_SCORE = 10.0

_DOMAIN_KEYWORD_RE = re.compile(
    r"(?:mrp|net|qty|quantity|weight|mfg|mfd|mkt|packed|packaging|use\s*by|"
    r"best\s*before|expiry|consumer|care|toll|email|india|salt|oil|rice|atta|"
    r"limited|ltd|pvt|foods|patanjali|nutrela|soya|chunks|granules|jeera|"
    r"turmeric|haldi|protein|ingredients|nutrition|fssai|incl|taxes|batch|lot)",
    re.IGNORECASE,
)


def rotate_pil_cw(pil_img: Image.Image, angle_cw: int) -> Image.Image:
    """Rotate a PIL image clockwise by 0, 90, 180, or 270 degrees without cropping."""
    norm = angle_cw % 360
    if norm == 0:
        return pil_img
    if norm == 90:
        return pil_img.transpose(Image.ROTATE_270)
    if norm == 180:
        return pil_img.transpose(Image.ROTATE_180)
    if norm == 270:
        return pil_img.transpose(Image.ROTATE_90)
    raise ValueError(f"Unsupported rotation angle: {angle_cw}")


def map_bbox_to_original(bbox: Dict[str, float], angle_cw: int) -> Dict[str, float]:
    """
    Map a normalized (0..100%) bounding box from a clockwise-rotated image
    back into the original (0-degree) image coordinate space.
    """
    norm = angle_cw % 360
    x = float(bbox.get("x", 0.0))
    y = float(bbox.get("y", 0.0))
    w = float(bbox.get("width", 0.0))
    h = float(bbox.get("height", 0.0))

    if norm == 0:
        return {"x": round(x, 2), "y": round(y, 2), "width": round(w, 2), "height": round(h, 2)}
    if norm == 90:
        ox = y
        oy = max(0.0, 100.0 - (x + w))
        return {"x": round(ox, 2), "y": round(oy, 2), "width": round(h, 2), "height": round(w, 2)}
    if norm == 180:
        ox = max(0.0, 100.0 - (x + w))
        oy = max(0.0, 100.0 - (y + h))
        return {"x": round(ox, 2), "y": round(oy, 2), "width": round(w, 2), "height": round(h, 2)}
    if norm == 270:
        ox = max(0.0, 100.0 - (y + h))
        oy = x
        return {"x": round(ox, 2), "y": round(oy, 2), "width": round(h, 2), "height": round(w, 2)}
    return {"x": round(x, 2), "y": round(y, 2), "width": round(w, 2), "height": round(h, 2)}


def remap_extracted_coordinates(
    words: List[Dict[str, Any]],
    lines: List[Dict[str, Any]],
    angle_cw: int,
) -> None:
    """Remap word and line normalized bounding boxes back to original coordinates in-place."""
    if angle_cw % 360 == 0:
        return
    for w in words:
        if "bbox" in w:
            w["bbox"] = map_bbox_to_original(w["bbox"], angle_cw)
    for ln in lines:
        if "bbox" in ln:
            ln["bbox"] = map_bbox_to_original(ln["bbox"], angle_cw)


def detect_osd_orientation(pil_img: Image.Image) -> Dict[str, Any]:
    """
    Attempt Tesseract OSD (--psm 0) orientation detection.
    Returns structured status; handles OSD failures gracefully without raising.
    """
    try:
        osd = pytesseract.image_to_osd(pil_img, output_type=Output.DICT)
        rotate = int(osd.get("rotate", 0)) % 360
        conf = float(osd.get("orientation_conf", 0.0) or 0.0)
        if rotate in VALID_ROTATIONS and conf >= OSD_MIN_CONFIDENCE:
            return {
                "attempted": True,
                "reliable": True,
                "rotate": rotate,
                "confidence": round(conf, 2),
                "error": None,
            }
        return {
            "attempted": True,
            "reliable": False,
            "rotate": None,
            "confidence": round(conf, 2),
            "error": "osd_low_confidence",
        }
    except Exception as exc:
        return {
            "attempted": True,
            "reliable": False,
            "rotate": None,
            "confidence": 0.0,
            "error": str(exc).splitlines()[0] if str(exc) else "osd_failed",
        }


def score_ocr_readability(words: List[Dict[str, Any]]) -> float:
    """
    Score OCR output readability based on confident alphanumeric tokens and packaging domain keywords
    so upright text beats rotated gibberish without relying on filenames.
    """
    if not words:
        return 0.0

    alpha_words = [
        w
        for w in words
        if sum(1 for c in w.get("text", "") if c.isalnum()) >= 2
        and (w.get("confidence") or 0.0) >= 0.40
    ]
    long_alpha = [
        w for w in alpha_words if sum(1 for c in w.get("text", "") if c.isalpha()) >= 3
    ]
    kw_hits = sum(
        1 for w in words
        if _DOMAIN_KEYWORD_RE.search(w.get("text", "") or "")
        and (w.get("confidence") or 0.0) >= 0.35
    )
    mean_conf = (
        sum((w.get("confidence") or 0.0) for w in alpha_words) / len(alpha_words)
        if alpha_words
        else 0.0
    )
    # Weight confidence strictly by genuine multi-letter content so 1-char/2-char artifacts cannot dominate
    conf_scale = min(1.0, len(long_alpha) / 3.0) if long_alpha else 0.25
    return round(
        len(long_alpha) * 2.0 + len(alpha_words) * 0.8 + kw_hits * 4.5 + mean_conf * 10.0 * conf_scale,
        2,
    )


def should_accept_rotation(score_zero: float, best_angle: int, best_score: float) -> bool:
    """Apply rotation only when the rotated candidate is meaningfully more readable than 0 deg."""
    if best_angle % 360 == 0:
        return False
    if score_zero < 5.0:
        return best_score >= MIN_LOW_BASELINE_WINNER_SCORE
    if score_zero < LOW_BASELINE_SCORE_THRESHOLD:
        return (
            best_score >= MIN_LOW_BASELINE_WINNER_SCORE
            and best_score >= score_zero + 4.0
            and best_score >= score_zero * 1.45
        )
    return (
        best_score >= score_zero + MIN_ROTATION_SCORE_DELTA
        and best_score >= score_zero * MIN_ROTATION_SCORE_RATIO
    )
