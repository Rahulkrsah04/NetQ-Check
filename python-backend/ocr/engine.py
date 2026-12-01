"""
NetQ Check — Python OCR Engine (pytesseract + OpenCV preprocessing)
Detects Tesseract availability, preprocesses uploaded images via OpenCV,
and returns structured text, confidence, word/line bounding boxes, and metadata.
"""

from __future__ import annotations

import io
import time
from typing import Any, Dict, Optional

import pytesseract
from PIL import Image
from pytesseract import Output

from image_processor import ImageValidationError, preprocess_label_image

from .confidence import compute_ocr_confidence
from .orientation import (
    EARLY_EXIT_READABILITY_SCORE,
    detect_osd_orientation,
    remap_extracted_coordinates,
    rotate_pil_cw,
    score_ocr_readability,
    should_accept_rotation,
)
from .response_schema import build_ocr_response
from .tesseract_config import SUPPORTED_LANGUAGES, TesseractConfig, resolve_tesseract_executable
from .text_extractor import extract_words_and_lines


class PythonOcrEngine:
    def __init__(self, tesseract_cmd: Optional[str] = None) -> None:
        self._explicit_cmd = tesseract_cmd

    def _configure_executable(self) -> Optional[str]:
        exe = resolve_tesseract_executable(self._explicit_cmd)
        if exe:
            pytesseract.pytesseract.tesseract_cmd = exe
        return exe

    def get_health(self) -> Dict[str, Any]:
        exe = self._configure_executable()
        if not exe:
            return {
                "status": "unavailable",
                "engine": "pytesseract",
                "tesseract_installed": False,
                "tesseract_version": None,
                "supported_languages": list(SUPPORTED_LANGUAGES.keys()),
                "default_psm": 6,
                "error": "Tesseract OCR executable not found on system.",
            }

        try:
            ver = str(pytesseract.get_tesseract_version())
            return {
                "status": "ok",
                "engine": "pytesseract",
                "tesseract_installed": True,
                "tesseract_version": ver,
                "supported_languages": list(SUPPORTED_LANGUAGES.keys()),
                "default_psm": 11,
            }
        except Exception as exc:
            return {
                "status": "unavailable",
                "engine": "pytesseract",
                "tesseract_installed": False,
                "tesseract_version": None,
                "supported_languages": list(SUPPORTED_LANGUAGES.keys()),
                "default_psm": 6,
                "error": f"Failed to query Tesseract version: {exc}",
            }

    def extract_from_bytes(
        self,
        image_bytes: bytes,
        filename: str = "",
        language: str = "eng",
        psm: Optional[int] = None,
        oem: int = 3,
        auto_orient: bool = True,
    ) -> tuple[Dict[str, Any], int]:
        started = time.perf_counter()
        effective_psm = 11 if psm is None else psm

        try:
            config = TesseractConfig(language=language, psm=effective_psm, oem=oem)
            cli_config = config.to_cli_config()
        except ValueError as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            return (
                build_ocr_response(
                    success=False,
                    language=language,
                    processing_time_ms=elapsed,
                    errors=[str(exc)],
                ),
                400,
            )

        exe = self._configure_executable()
        if not exe:
            elapsed = (time.perf_counter() - started) * 1000.0
            return (
                build_ocr_response(
                    success=False,
                    language=language,
                    processing_time_ms=elapsed,
                    errors=["Tesseract OCR executable is not installed or not found."],
                ),
                503,
            )

        try:
            prep_result = preprocess_label_image(image_bytes, filename=filename)
        except ImageValidationError as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            return (
                build_ocr_response(
                    success=False,
                    language=language,
                    processing_time_ms=elapsed,
                    errors=[str(exc)],
                ),
                400,
            )
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            return (
                build_ocr_response(
                    success=False,
                    language=language,
                    processing_time_ms=elapsed,
                    errors=[f"OpenCV preprocessing error: {exc}"],
                ),
                500,
            )

        try:
            with Image.open(io.BytesIO(prep_result.png_bytes)) as base_img:
                applied_rotation = 0
                orientation_method = "disabled"
                osd_info: Dict[str, Any] = {
                    "attempted": False,
                    "reliable": False,
                    "rotate": None,
                    "confidence": 0.0,
                    "error": None,
                }
                zero_score = 0.0
                best_score = 0.0

                def _run_data(pil_candidate: Image.Image) -> tuple[list[Dict[str, Any]], list[Dict[str, Any]], float]:
                    cw, ch = pil_candidate.size
                    dd = pytesseract.image_to_data(
                        pil_candidate,
                        lang=config.language,
                        config=cli_config,
                        output_type=Output.DICT,
                    )
                    c_words, c_lines = extract_words_and_lines(dd, cw, ch)
                    return c_words, c_lines, score_ocr_readability(c_words)

                if auto_orient:
                    osd_info = detect_osd_orientation(base_img)
                    if osd_info["reliable"] and osd_info["rotate"] is not None:
                        applied_rotation = int(osd_info["rotate"]) % 360
                        orientation_method = "osd"
                        winning_img = rotate_pil_cw(base_img, applied_rotation)
                        words, lines, best_score = _run_data(winning_img)
                        zero_score = best_score if applied_rotation == 0 else 0.0
                    else:
                        words_0, lines_0, zero_score = _run_data(base_img)
                        words, lines, best_score = words_0, lines_0, zero_score
                        winning_img = base_img
                        orientation_method = "readability_0deg"

                        if zero_score < EARLY_EXIT_READABILITY_SCORE:
                            best_candidate_rot = 0
                            best_candidate_words = words_0
                            best_candidate_lines = lines_0
                            best_candidate_score = zero_score
                            best_candidate_img = base_img

                            for rot in (90, 180, 270):
                                cand_img = rotate_pil_cw(base_img, rot)
                                c_words, c_lines, c_score = _run_data(cand_img)
                                if c_score > best_candidate_score:
                                    best_candidate_rot = rot
                                    best_candidate_words = c_words
                                    best_candidate_lines = c_lines
                                    best_candidate_score = c_score
                                    best_candidate_img = cand_img
                                if best_candidate_score >= EARLY_EXIT_READABILITY_SCORE:
                                    break

                            if should_accept_rotation(zero_score, best_candidate_rot, best_candidate_score):
                                applied_rotation = best_candidate_rot
                                words = best_candidate_words
                                lines = best_candidate_lines
                                best_score = best_candidate_score
                                winning_img = best_candidate_img
                                orientation_method = "readability_fallback"
                else:
                    winning_img = base_img
                    words, lines, best_score = _run_data(winning_img)
                    zero_score = best_score

                raw_text = pytesseract.image_to_string(
                    winning_img,
                    lang=config.language,
                    config=cli_config,
                ) or ""
                if not raw_text.strip() and lines:
                    raw_text = "\n".join(ln["text"] for ln in lines)

                remap_extracted_coordinates(words, lines, applied_rotation)
        except pytesseract.TesseractNotFoundError:
            elapsed = (time.perf_counter() - started) * 1000.0
            return (
                build_ocr_response(
                    success=False,
                    language=language,
                    processing_time_ms=elapsed,
                    image_metadata=prep_result.metadata,
                    errors=["Tesseract OCR executable is not installed or not accessible."],
                ),
                503,
            )
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            return (
                build_ocr_response(
                    success=False,
                    language=language,
                    processing_time_ms=elapsed,
                    image_metadata=prep_result.metadata,
                    errors=[f"Python OCR extraction failed: {exc}"],
                ),
                500,
            )

        mean_conf = compute_ocr_confidence(words)
        elapsed = (time.perf_counter() - started) * 1000.0
        response_metadata = dict(prep_result.metadata)
        response_metadata["orientation"] = {
            "appliedRotation": applied_rotation,
            "method": orientation_method,
            "osdAttempted": osd_info["attempted"],
            "osdReliable": osd_info["reliable"],
            "osdConfidence": osd_info["confidence"],
            "readabilityScore": best_score,
            "baselineScore0": zero_score,
            "psmUsed": config.psm,
        }

        return (
            build_ocr_response(
                success=True,
                language=config.language,
                raw_text=raw_text.strip(),
                words=words,
                lines=lines,
                confidence=mean_conf,
                processing_time_ms=elapsed,
                image_metadata=response_metadata,
                errors=[],
            ),
            200,
        )
