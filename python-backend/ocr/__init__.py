"""NetQ Check — Modular Python OCR Package (Phase 10B)."""

from .confidence import compute_ocr_confidence
from .engine import PythonOcrEngine
from .orientation import (
    detect_osd_orientation,
    map_bbox_to_original,
    score_ocr_readability,
    should_accept_rotation,
)
from .response_schema import build_ocr_response
from .tesseract_config import SUPPORTED_LANGUAGES, TesseractConfig, resolve_tesseract_executable
from .text_extractor import extract_words_and_lines

__all__ = [
    "PythonOcrEngine",
    "SUPPORTED_LANGUAGES",
    "TesseractConfig",
    "build_ocr_response",
    "compute_ocr_confidence",
    "detect_osd_orientation",
    "extract_words_and_lines",
    "map_bbox_to_original",
    "resolve_tesseract_executable",
    "score_ocr_readability",
    "should_accept_rotation",
]
