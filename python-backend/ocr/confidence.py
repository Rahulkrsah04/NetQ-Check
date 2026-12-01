"""Confidence aggregation helpers for Python Tesseract OCR output."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def compute_ocr_confidence(words: List[Dict[str, Any]]) -> Optional[float]:
    """
    Compute mean normalized word confidence (0.0 - 1.0) from valid word scores.
    Returns None when no valid confidence values exist (never invents synthetic scores).
    """
    valid_scores = [
        float(w["confidence"])
        for w in words
        if isinstance(w.get("confidence"), (int, float)) and 0.0 <= float(w["confidence"]) <= 1.0
    ]
    if not valid_scores:
        return None
    return round(sum(valid_scores) / len(valid_scores), 4)
