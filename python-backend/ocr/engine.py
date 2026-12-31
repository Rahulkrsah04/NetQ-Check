"""
NetQ Check — Python OCR Engine (pytesseract + OpenCV preprocessing)
Detects Tesseract availability, preprocesses uploaded images via OpenCV,
and returns structured text, confidence, word/line bounding boxes, and metadata.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
import pytesseract
from PIL import Image
from pytesseract import Output

from image_processor import ImageValidationError, preprocess_label_image

from .confidence import compute_ocr_confidence
from .orientation import (
    EARLY_EXIT_READABILITY_SCORE,
    remap_extracted_coordinates,
    score_ocr_readability,
    should_accept_rotation,
)
from .response_schema import build_ocr_response
from .focused_recheck import recover_front_identity, recover_date_rows
from .roi_recovery import (
    merge_dense_psm6_lines,
    needs_dot_matrix_recovery,
    recover_dot_matrix_regions,
)
from .tess_capi import extract_words_and_lines_capi, get_capi_version
from .tesseract_config import SUPPORTED_LANGUAGES, TesseractConfig, resolve_tesseract_executable
from .text_extractor import extract_words_and_lines


logger = logging.getLogger("netq.ocr")
_VERSION_CACHE: Dict[str, str] = {}


def _reconstruct_raw_text(lines: List[Dict[str, Any]]) -> str:
    """Reconstruct paragraph-aware text from extracted Tesseract lines without a second OCR pass."""
    if not lines:
        return ""
    parts: List[str] = []
    prev_bp: Optional[tuple[Any, Any]] = None
    for ln in lines:
        txt = (ln.get("text") or "").strip()
        if not txt:
            continue
        bp = (ln.get("block_num"), ln.get("par_num"))
        if prev_bp is not None and bp != prev_bp:
            parts.append("")
        parts.append(txt)
        prev_bp = bp
    return "\n".join(parts)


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
            ver = _VERSION_CACHE.get(exe)
            if not ver:
                ver = get_capi_version(exe) or str(pytesseract.get_tesseract_version())
                _VERSION_CACHE[exe] = ver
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
        scan_id: str = "",
        image_id: str = "",
        image_type: str = "",
    ) -> tuple[Dict[str, Any], int]:
        started = time.perf_counter()
        effective_psm = 11 if psm is None else psm

        t_cfg0 = time.perf_counter()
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
        tesseract_init_ms = round((time.perf_counter() - t_cfg0) * 1000.0, 2)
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
            prep_result = preprocess_label_image(image_bytes, filename=filename, encode_png=False)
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

        osd_ms = 0.0
        ocr_pass0_ms = 0.0
        ocr_rot_passes_ms = 0.0
        ocr_raw_string_ms = 0.0
        bbox_remap_ms = 0.0
        pil_open_ms = 0.0
        ocr_passes = 0
        subprocess_calls = 0
        worker_mode = "capi_persistent"

        try:
            base_gray = prep_result.gray_image
            if base_gray is None:
                arr = np.frombuffer(prep_result.png_bytes, dtype=np.uint8)
                base_gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)

            applied_rotation = 0
            orientation_method = "disabled"
            zero_score = 0.0
            best_score = 0.0

            def _run_data_gray(
                gray_candidate: np.ndarray,
                psm_override: Optional[int] = None,
            ) -> tuple[list[Dict[str, Any]], list[Dict[str, Any]], float]:
                nonlocal ocr_passes, subprocess_calls, worker_mode
                if (
                    gray_candidate is None
                    or getattr(gray_candidate, "size", 0) == 0
                    or gray_candidate.shape[0] < 16
                    or gray_candidate.shape[1] < 16
                ):
                    shape = getattr(gray_candidate, "shape", None)
                    logger.warning(
                        "OCR_INPUT_TOO_SMALL scanId=%s imageId=%s imageType=%s shape=%s minReq=16x16",
                        scan_id or "-",
                        image_id or "-",
                        image_type or "-",
                        shape,
                    )
                    return [], [], 0.0
                ocr_passes += 1
                run_psm = config.psm if psm_override is None else psm_override
                capi_res = extract_words_and_lines_capi(
                    gray_candidate,
                    tesseract_exe=exe,
                    language=config.language,
                    oem=config.oem,
                    psm=run_psm,
                )
                if capi_res is not None:
                    c_words, c_lines = capi_res
                    return c_words, c_lines, score_ocr_readability(c_words)

                worker_mode = "pytesseract_subprocess"
                subprocess_calls += 1
                ch, cw = gray_candidate.shape[:2]
                pil_cand = Image.fromarray(gray_candidate)
                run_cli_cfg = (
                    cli_config
                    if psm_override is None
                    else TesseractConfig(language=config.language, psm=run_psm, oem=config.oem).to_cli_config()
                )
                dd = pytesseract.image_to_data(
                    pil_cand,
                    lang=config.language,
                    config=run_cli_cfg,
                    output_type=Output.DICT,
                )
                c_words, c_lines = extract_words_and_lines(dd, cw, ch)
                return c_words, c_lines, score_ocr_readability(c_words)

            t_p0 = time.perf_counter()
            words_0, lines_0, zero_score = _run_data_gray(base_gray)
            ocr_pass0_ms = round((time.perf_counter() - t_p0) * 1000.0, 2)
            words, lines, best_score = words_0, lines_0, zero_score
            best_gray = base_gray
            best_rot_code: Optional[int] = None

            if auto_orient:
                orientation_method = "readability_0deg"
                if zero_score < EARLY_EXIT_READABILITY_SCORE:
                    t_rot0 = time.perf_counter()
                    best_candidate_rot = 0
                    best_candidate_rot_code: Optional[int] = None
                    best_candidate_gray = base_gray
                    best_candidate_words = words_0
                    best_candidate_lines = lines_0
                    best_candidate_score = zero_score

                    rot_ops = (
                        (90, cv2.ROTATE_90_CLOCKWISE),
                        (180, cv2.ROTATE_180),
                        (270, cv2.ROTATE_90_COUNTERCLOCKWISE),
                    )
                    for rot, cv_rot_code in rot_ops:
                        cand_gray = cv2.rotate(base_gray, cv_rot_code)
                        c_words, c_lines, c_score = _run_data_gray(cand_gray)
                        if c_score > best_candidate_score:
                            best_candidate_rot = rot
                            best_candidate_rot_code = cv_rot_code
                            best_candidate_gray = cand_gray
                            best_candidate_words = c_words
                            best_candidate_lines = c_lines
                            best_candidate_score = c_score
                        if best_candidate_score >= EARLY_EXIT_READABILITY_SCORE:
                            break

                    if should_accept_rotation(zero_score, best_candidate_rot, best_candidate_score):
                        applied_rotation = best_candidate_rot
                        best_rot_code = best_candidate_rot_code
                        best_gray = best_candidate_gray
                        words = best_candidate_words
                        lines = best_candidate_lines
                        best_score = best_candidate_score
                        orientation_method = "readability_fallback"
                    ocr_rot_passes_ms = round((time.perf_counter() - t_rot0) * 1000.0, 2)

            if config.psm == 11 and (len(lines) >= 6 or sum(len(ln.get("text", "")) for ln in lines) >= 120):
                t_dense0 = time.perf_counter()
                _, dense_lines, _ = _run_data_gray(best_gray, psm_override=6)
                lines = merge_dense_psm6_lines(lines, dense_lines)
                ocr_rot_passes_ms = round(ocr_rot_passes_ms + (time.perf_counter() - t_dense0) * 1000.0, 2)

            if best_score < 22.0 and best_gray is not None:
                t_inv0 = time.perf_counter()
                raw_for_inv = prep_result.raw_gray_image if prep_result.raw_gray_image is not None else best_gray
                if prep_result.raw_gray_image is not None and best_rot_code is not None:
                    raw_for_inv = cv2.rotate(prep_result.raw_gray_image, best_rot_code)
                inv_candidate = 255 - raw_for_inv
                _, inv_lines, inv_score = _run_data_gray(inv_candidate, psm_override=6)
                if inv_lines and inv_score >= 6.0:
                    lines = merge_dense_psm6_lines(lines, inv_lines)
                ocr_rot_passes_ms = round(ocr_rot_passes_ms + (time.perf_counter() - t_inv0) * 1000.0, 2)

            if needs_dot_matrix_recovery(lines):
                t_roi0 = time.perf_counter()
                raw_src = prep_result.raw_gray_image if prep_result.raw_gray_image is not None else best_gray
                if prep_result.raw_gray_image is not None and best_rot_code is not None:
                    raw_src = cv2.rotate(prep_result.raw_gray_image, best_rot_code)
                roi_lines = recover_dot_matrix_regions(
                    raw_src,
                    lines,
                    lambda img_cand, psm_mode: _run_data_gray(img_cand, psm_override=psm_mode)[:2],
                    scan_id=scan_id,
                    image_id=image_id,
                    image_type=image_type,
                )
                if roi_lines:
                    lines.extend(roi_lines)
                ocr_rot_passes_ms = round(ocr_rot_passes_ms + (time.perf_counter() - t_roi0) * 1000.0, 2)

            # Re-read only isolated identity/date regions that already have OCR
            # anchors. Keep the initial transcript and all original score evidence.
            raw_src = prep_result.raw_gray_image if prep_result.raw_gray_image is not None else best_gray
            if prep_result.raw_gray_image is not None and best_rot_code is not None:
                raw_src = cv2.rotate(prep_result.raw_gray_image, best_rot_code)
            run_recheck = lambda candidate, psm: _run_data_gray(candidate, psm_override=psm)[:2]
            try:
                if "front" in (image_type or "").lower():
                    focused = recover_front_identity(raw_src, lines, run_recheck)
                    if focused:
                        lines = focused + lines
                if any(row.get("source") == "dot_matrix_roi" for row in lines):
                    lines.extend(recover_date_rows(raw_src, lines, run_recheck))
            except Exception:
                # Re-reading is optional: the initial OCR remains usable.
                logger.exception("Focused declaration recheck failed")

            raw_text = _reconstruct_raw_text(lines)

            t_map0 = time.perf_counter()
            remap_extracted_coordinates(words, lines, applied_rotation)
            bbox_remap_ms = round((time.perf_counter() - t_map0) * 1000.0, 2)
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
        elapsed = round((time.perf_counter() - started) * 1000.0, 2)
        ocr_exec_total_ms = round(ocr_pass0_ms + ocr_rot_passes_ms + ocr_raw_string_ms, 2)
        timings = {
            "tesseractInitMs": tesseract_init_ms,
            "preprocessMs": prep_result.metadata.get("processingTimeMs", 0.0),
            "preprocessBreakdown": prep_result.metadata.get("timings", {}),
            "pilOpenMs": pil_open_ms,
            "osdMs": osd_ms,
            "ocrPass0Ms": ocr_pass0_ms,
            "ocrRotationPassesMs": ocr_rot_passes_ms,
            "ocrRawStringMs": ocr_raw_string_ms,
            "ocrExecTotalMs": ocr_exec_total_ms,
            "bboxRemapMs": bbox_remap_ms,
            "totalExtractMs": elapsed,
            "ocrPasses": ocr_passes,
            "tesseractCalls": subprocess_calls,
            "ocrWorkerMode": worker_mode,
        }

        logger.info(
            "OCR_TIMING %s",
            json.dumps(
                {
                    "scanId": scan_id or None,
                    "imageId": image_id or None,
                    "imageType": image_type or None,
                    "bytesIn": len(image_bytes),
                    "origDims": f"{prep_result.metadata.get('originalWidth')}x{prep_result.metadata.get('originalHeight')}",
                    "procDims": f"{prep_result.metadata.get('processedWidth')}x{prep_result.metadata.get('processedHeight')}",
                    "ocrInputDims": f"{int(best_gray.shape[1])}x{int(best_gray.shape[0])}" if best_gray is not None else None,
                    "dims": f"{prep_result.metadata.get('originalWidth')}x{prep_result.metadata.get('originalHeight')}->{prep_result.metadata.get('processedWidth')}x{prep_result.metadata.get('processedHeight')}",
                    "orientationMethod": orientation_method,
                    "appliedRotation": applied_rotation,
                    "ocrWorkerMode": worker_mode,
                    "ocrPasses": ocr_passes,
                    "tesseractCalls": subprocess_calls,
                    "timings": timings,
                },
                sort_keys=True,
            ),
        )

        response_metadata = dict(prep_result.metadata)
        response_metadata["orientation"] = {
            "appliedRotation": applied_rotation,
            "method": orientation_method,
            "osdAttempted": False,
            "osdReliable": False,
            "osdConfidence": 0.0,
            "readabilityScore": best_score,
            "baselineScore0": zero_score,
            "psmUsed": config.psm,
        }
        response_metadata["timings"] = timings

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
