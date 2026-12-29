"""
NetQ Check — Persistent In-Process Tesseract C-API Worker (Phase 11)
Eliminates repeated subprocess spawning, temp PNG I/O, and LSTM model reloads
by maintaining a thread-local TessBaseAPI handle (safe for Gunicorn --threads 2)
with automatic fallback to pytesseract when unavailable.
"""

from __future__ import annotations

import atexit
import ctypes
import ctypes.util
import logging
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .text_extractor import extract_words_and_lines

logger = logging.getLogger("netq.ocr.capi")

_LOAD_LOCK = threading.Lock()
_LIB: Any = None
_LIB_LOAD_ATTEMPTED = False
_LIB_EXE_KEY: Optional[str] = None
_THREAD_STATE = threading.local()
_ALL_HANDLES: List[Tuple[Any, int]] = []
_HANDLES_LOCK = threading.Lock()


def _find_library_candidates(tesseract_exe: Optional[str]) -> List[str]:
    candidates: List[str] = []
    if tesseract_exe:
        exe_dir = Path(tesseract_exe).resolve().parent
        for name in (
            "libtesseract-5.dll",
            "libtesseract-4.dll",
            "tesseract55.dll",
            "libtesseract.so.5",
            "libtesseract.so",
            "libtesseract.dylib",
        ):
            p = exe_dir / name
            if p.is_file():
                candidates.append(str(p))

    found = ctypes.util.find_library("tesseract")
    if found:
        candidates.append(found)

    for fallback in ("libtesseract.so.5", "libtesseract.so", "libtesseract-5.dll"):
        if fallback not in candidates:
            candidates.append(fallback)
    return candidates


def _find_tessdata_dir(tesseract_exe: Optional[str]) -> Optional[bytes]:
    env_prefix = (os.environ.get("TESSDATA_PREFIX") or "").strip()
    if env_prefix and Path(env_prefix).is_dir():
        return env_prefix.encode("utf-8")

    if tesseract_exe:
        sibling = Path(tesseract_exe).resolve().parent / "tessdata"
        if sibling.is_dir():
            return str(sibling).encode("utf-8")

    for linux_dir in (
        "/usr/share/tesseract-ocr/5/tessdata",
        "/usr/share/tesseract-ocr/4.00/tessdata",
        "/usr/share/tesseract-ocr/tessdata",
        "/usr/share/tessdata",
    ):
        if Path(linux_dir).is_dir():
            return linux_dir.encode("utf-8")
    return None


def _load_tesseract_lib(tesseract_exe: Optional[str]) -> Any:
    global _LIB, _LIB_LOAD_ATTEMPTED, _LIB_EXE_KEY
    with _LOAD_LOCK:
        if _LIB is not None and _LIB_EXE_KEY == tesseract_exe:
            return _LIB
        if _LIB_LOAD_ATTEMPTED and _LIB_EXE_KEY == tesseract_exe:
            return _LIB

        _LIB_LOAD_ATTEMPTED = True
        _LIB_EXE_KEY = tesseract_exe
        for cand in _find_library_candidates(tesseract_exe):
            try:
                lib = ctypes.CDLL(cand)
                lib.TessBaseAPICreate.restype = ctypes.c_void_p
                lib.TessBaseAPIDelete.argtypes = [ctypes.c_void_p]
                lib.TessBaseAPIDelete.restype = None
                lib.TessBaseAPIInit2.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_char_p,
                    ctypes.c_char_p,
                    ctypes.c_int,
                ]
                lib.TessBaseAPIInit2.restype = ctypes.c_int
                lib.TessBaseAPISetPageSegMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
                lib.TessBaseAPISetPageSegMode.restype = None
                lib.TessBaseAPISetImage.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                ]
                lib.TessBaseAPISetImage.restype = None
                if hasattr(lib, "TessBaseAPISetSourceResolution"):
                    lib.TessBaseAPISetSourceResolution.argtypes = [ctypes.c_void_p, ctypes.c_int]
                    lib.TessBaseAPISetSourceResolution.restype = None
                if hasattr(lib, "TessBaseAPISetVariable"):
                    lib.TessBaseAPISetVariable.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
                    lib.TessBaseAPISetVariable.restype = ctypes.c_int
                lib.TessBaseAPIGetTsvText.argtypes = [ctypes.c_void_p, ctypes.c_int]
                lib.TessBaseAPIGetTsvText.restype = ctypes.c_void_p
                lib.TessDeleteText.argtypes = [ctypes.c_void_p]
                lib.TessDeleteText.restype = None
                lib.TessVersion.restype = ctypes.c_char_p
                _LIB = lib
                logger.info("Loaded persistent libtesseract library from %s", cand)
                return _LIB
            except Exception:
                continue

        _LIB = None
        return None


def _cleanup_handles() -> None:
    with _HANDLES_LOCK:
        for lib, handle in _ALL_HANDLES:
            try:
                lib.TessBaseAPIDelete(handle)
            except Exception:
                pass
        _ALL_HANDLES.clear()


atexit.register(_cleanup_handles)


def _get_thread_api(tesseract_exe: Optional[str], language: str, oem: int) -> Optional[Tuple[Any, int]]:
    lib = _load_tesseract_lib(tesseract_exe)
    if lib is None:
        return None

    handles = getattr(_THREAD_STATE, "handles", None)
    if handles is None:
        handles = {}
        _THREAD_STATE.handles = handles

    key = (tesseract_exe, language, oem)
    if key in handles:
        return lib, handles[key]

    api = lib.TessBaseAPICreate()
    if not api:
        return None

    tessdata = _find_tessdata_dir(tesseract_exe)
    rc = lib.TessBaseAPIInit2(api, tessdata, language.encode("utf-8"), int(oem))
    if rc != 0:
        lib.TessBaseAPIDelete(api)
        return None

    if hasattr(lib, "TessBaseAPISetVariable"):
        # Match pytesseract PNG default (70 DPI) cleanly without resolution warning spam
        lib.TessBaseAPISetVariable(api, b"user_defined_dpi", b"70")
        lib.TessBaseAPISetVariable(api, b"debug_file", os.devnull.encode("utf-8"))

    handles[key] = api
    with _HANDLES_LOCK:
        _ALL_HANDLES.append((lib, api))
    return lib, api


def _tsv_to_data_dict(tsv_text: str) -> Dict[str, List[Any]]:
    cols: Dict[str, List[Any]] = {
        "block_num": [],
        "par_num": [],
        "line_num": [],
        "left": [],
        "top": [],
        "width": [],
        "height": [],
        "conf": [],
        "text": [],
    }
    for row in tsv_text.splitlines():
        parts = row.split("\t")
        if len(parts) < 12 or not parts[0].isdigit():
            continue
        cols["block_num"].append(parts[2])
        cols["par_num"].append(parts[3])
        cols["line_num"].append(parts[4])
        cols["left"].append(parts[6])
        cols["top"].append(parts[7])
        cols["width"].append(parts[8])
        cols["height"].append(parts[9])
        cols["conf"].append(parts[10])
        cols["text"].append("\t".join(parts[11:]))
    return cols


def extract_words_and_lines_capi(
    gray_image: np.ndarray,
    *,
    tesseract_exe: Optional[str],
    language: str,
    oem: int,
    psm: int,
) -> Optional[Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]]:
    """
    Run in-process OCR on a 2D uint8 grayscale numpy array using persistent TessBaseAPI.
    Returns None if the C API is unavailable so callers can cleanly fall back to pytesseract.
    """
    resolved = _get_thread_api(tesseract_exe, language, oem)
    if resolved is None:
        return None
    lib, api = resolved

    arr = gray_image
    if arr.ndim == 3:
        arr = arr[:, :, 0]
    if arr.dtype != np.uint8 or not arr.flags["C_CONTIGUOUS"]:
        arr = np.ascontiguousarray(arr, dtype=np.uint8)

    h, w = arr.shape[:2]
    lib.TessBaseAPISetPageSegMode(api, int(psm))
    lib.TessBaseAPISetImage(api, arr.ctypes.data, int(w), int(h), 1, int(w))
    if hasattr(lib, "TessBaseAPISetSourceResolution"):
        lib.TessBaseAPISetSourceResolution(api, 70)
    ptr = lib.TessBaseAPIGetTsvText(api, 0)
    if not ptr:
        return [], []
    try:
        raw_cstr = ctypes.cast(ptr, ctypes.c_char_p).value
        if raw_cstr is None:
            return [], []
        tsv_text = raw_cstr.decode("utf-8", errors="replace")
    finally:
        lib.TessDeleteText(ptr)

    data_dict = _tsv_to_data_dict(tsv_text)
    return extract_words_and_lines(data_dict, int(w), int(h))


def get_capi_version(tesseract_exe: Optional[str]) -> Optional[str]:
    lib = _load_tesseract_lib(tesseract_exe)
    if lib is None:
        return None
    try:
        ver = lib.TessVersion()
        return ver.decode("utf-8", errors="replace") if ver else None
    except Exception:
        return None
