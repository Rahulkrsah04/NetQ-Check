"""
NetQ Check — Controlled OpenCV Image Preprocessing for Label OCR
Preserves aspect ratio, avoids aggressive transformations that destroy printed text,
and returns a clean PNG buffer + deterministic processing metadata.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, Tuple

import cv2
import numpy as np

MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB
MIN_LONGEST_DIM = 1350
UPSCALE_TARGET_DIM = 1800
MAX_LONGEST_DIM = 1800
MAX_DECODED_DIM = 12000
MAX_DECODED_PIXELS = 40_000_000

ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


class ImageValidationError(ValueError):
    """Raised when the uploaded payload cannot be validated or decoded as an image."""


@dataclass
class PreprocessResult:
    png_bytes: bytes
    metadata: Dict[str, Any]
    gray_image: np.ndarray | None = None
    raw_gray_image: np.ndarray | None = None


def validate_and_decode(image_bytes: bytes, filename: str = "") -> np.ndarray:
    """Validate payload size/extension and decode into a BGR numpy array."""
    if not image_bytes:
        raise ImageValidationError("Uploaded image payload is empty.")

    if len(image_bytes) > MAX_FILE_BYTES:
        raise ImageValidationError(
            f"Image size ({len(image_bytes)} bytes) exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MB limit."
        )

    if filename and "." in filename:
        ext = "." + filename.rsplit(".", 1)[-1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ImageValidationError(
                f"Unsupported image format '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
            )

    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    decoded = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if decoded is None or decoded.size == 0:
        raise ImageValidationError("Unable to decode image. File may be corrupted or not a valid image.")

    height, width = decoded.shape[:2]
    if width < 16 or height < 16:
        raise ImageValidationError(f"Image dimensions ({width}x{height}) are too small for OCR.")
    if width > MAX_DECODED_DIM or height > MAX_DECODED_DIM or (width * height) > MAX_DECODED_PIXELS:
        raise ImageValidationError(
            f"Image dimensions ({width}x{height}) exceed safe processing limits ({MAX_DECODED_DIM}px max edge)."
        )

    return decoded


def compute_target_dimensions(width: int, height: int) -> Tuple[int, int, bool, str]:
    """
    Preserve aspect ratio and resize only when required:
    - Upscale small images (< 1350px longest side) toward 1800px (capped at 2x).
    - Downscale oversized images (> 1800px longest side) to 1800px.
    - Leave well-sized images untouched.
    """
    longest = max(width, height)

    if longest < MIN_LONGEST_DIM:
        scale = min(2.0, UPSCALE_TARGET_DIM / float(longest))
        new_w = max(1, int(round(width * scale)))
        new_h = max(1, int(round(height * scale)))
        return new_w, new_h, True, "upscale_cubic"

    if longest > MAX_LONGEST_DIM:
        scale = MAX_LONGEST_DIM / float(longest)
        new_w = max(1, int(round(width * scale)))
        new_h = max(1, int(round(height * scale)))
        return new_w, new_h, True, "downscale_area"

    return width, height, False, "none"


def should_apply_adaptive_threshold(gray: np.ndarray) -> bool:
    """
    Apply thresholding only when suitable:
    - Avoid binarizing colorful/dark/already-crisp packaging where global/adaptive
      thresholding can break thin or inverted glyphs.
    - Apply gentle adaptive thresholding only on low-contrast, bright-background
      scans (high mean luminance, low standard deviation).
    """
    mean_val = float(np.mean(gray))
    std_val = float(np.std(gray))
    return mean_val > 145.0 and std_val < 38.0


def preprocess_label_image(
    image_bytes: bytes,
    filename: str = "",
    *,
    encode_png: bool = True,
) -> PreprocessResult:
    """Run controlled OpenCV preprocessing and optionally encode the result as PNG."""
    started = time.perf_counter()

    t_dec0 = time.perf_counter()
    bgr = validate_and_decode(image_bytes, filename=filename)
    decode_ms = round((time.perf_counter() - t_dec0) * 1000.0, 2)
    orig_h, orig_w = bgr.shape[:2]

    # 1. Aspect-ratio-preserving resize only when required
    t_res0 = time.perf_counter()
    target_w, target_h, resized, resize_mode = compute_target_dimensions(orig_w, orig_h)
    if resized:
        interp = cv2.INTER_CUBIC if resize_mode == "upscale_cubic" else cv2.INTER_AREA
        working = cv2.resize(bgr, (target_w, target_h), interpolation=interp)
    else:
        working = bgr
    resize_ms = round((time.perf_counter() - t_res0) * 1000.0, 2)

    # 2. Convert to grayscale
    t_prep0 = time.perf_counter()
    gray = cv2.cvtColor(working, cv2.COLOR_BGR2GRAY)

    # 3. Edge-preserving denoising (bilateral filter keeps printed characters sharp)
    denoised = cv2.bilateralFilter(gray, d=5, sigmaColor=35, sigmaSpace=35)

    # 4. Gentle local contrast normalization (CLAHE)
    clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)
    denoise_clahe_ms = round((time.perf_counter() - t_prep0) * 1000.0, 2)

    # 5. Conditional thresholding (only when low-contrast bright-background scan)
    t_th0 = time.perf_counter()
    threshold_applied = False
    if should_apply_adaptive_threshold(enhanced):
        output = cv2.adaptiveThreshold(
            enhanced,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            25,
            11,
        )
        threshold_applied = True
    else:
        output = enhanced
    threshold_ms = round((time.perf_counter() - t_th0) * 1000.0, 2)

    t_enc0 = time.perf_counter()
    png_bytes = b""
    if encode_png:
        ok, encoded = cv2.imencode(".png", output, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        if not ok:
            raise RuntimeError("OpenCV failed to encode preprocessed image as PNG.")
        png_bytes = encoded.tobytes()
    encode_ms = round((time.perf_counter() - t_enc0) * 1000.0, 2)

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    pipeline_steps = ["grayscale", "bilateral_denoise", "clahe_contrast"]
    if resized:
        pipeline_steps.insert(0, resize_mode)
    if threshold_applied:
        pipeline_steps.append("adaptive_threshold")

    metadata = {
        "engine": "opencv-python-headless",
        "opencvVersion": cv2.__version__,
        "originalWidth": orig_w,
        "originalHeight": orig_h,
        "processedWidth": int(output.shape[1]),
        "processedHeight": int(output.shape[0]),
        "resized": resized,
        "resizeMode": resize_mode,
        "thresholdApplied": threshold_applied,
        "pipeline": pipeline_steps,
        "processingTimeMs": elapsed_ms,
        "timings": {
            "decodeMs": decode_ms,
            "resizeMs": resize_ms,
            "denoiseClaheMs": denoise_clahe_ms,
            "thresholdMs": threshold_ms,
            "encodeMs": encode_ms,
            "totalPreprocessMs": elapsed_ms,
        },
    }

    return PreprocessResult(png_bytes=png_bytes, metadata=metadata, gray_image=output, raw_gray_image=gray)
