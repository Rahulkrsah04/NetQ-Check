"""Structured response schema builder for Python OCR API."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def build_ocr_response(
    *,
    success: bool,
    language: str,
    raw_text: str = "",
    words: Optional[List[Dict[str, Any]]] = None,
    lines: Optional[List[Dict[str, Any]]] = None,
    confidence: Optional[float] = None,
    processing_time_ms: float = 0.0,
    image_metadata: Optional[Dict[str, Any]] = None,
    errors: Optional[List[str]] = None,
    engine: str = "pytesseract",
) -> Dict[str, Any]:
    return {
        "success": bool(success),
        "engine": engine,
        "language": language,
        "raw_text": raw_text,
        "words": words if words is not None else [],
        "lines": lines if lines is not None else [],
        "confidence": confidence,
        "processing_time_ms": round(float(processing_time_ms), 2),
        "image_metadata": image_metadata if image_metadata is not None else {},
        "errors": errors if errors is not None else [],
    }
