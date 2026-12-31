"""Word and line extraction from pytesseract image_to_data output."""

from __future__ import annotations

from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple


def _safe_float(val: Any) -> Optional[float]:
    try:
        parsed = float(val)
        return parsed
    except (TypeError, ValueError):
        return None


def _normalize_box(left: int, top: int, width: int, height: int, img_w: int, img_h: int) -> Dict[str, float]:
    if img_w <= 0 or img_h <= 0:
        return {"x": 0.0, "y": 0.0, "width": 0.0, "height": 0.0}
    return {
        "x": round((left / img_w) * 100.0, 2),
        "y": round((top / img_h) * 100.0, 2),
        "width": round((width / img_w) * 100.0, 2),
        "height": round((height / img_h) * 100.0, 2),
    }


def extract_words_and_lines(
    data: Dict[str, List[Any]],
    img_width: int,
    img_height: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Parse pytesseract Output.DICT into structured word-level and line-level items
    with normalized percentage bounding boxes (0..100) compatible with NetQ Check.
    """
    texts = data.get("text") or []
    confs = data.get("conf") or []
    lefts = data.get("left") or []
    tops = data.get("top") or []
    widths = data.get("width") or []
    heights = data.get("height") or []
    blocks = data.get("block_num") or []
    pars = data.get("par_num") or []
    lines_num = data.get("line_num") or []

    words: List[Dict[str, Any]] = []
    line_groups: "OrderedDict[Tuple[int, int, int], List[Dict[str, Any]]]" = OrderedDict()

    count = len(texts)
    for idx in range(count):
        token = str(texts[idx] or "").strip()
        if not token:
            continue

        raw_conf = _safe_float(confs[idx]) if idx < len(confs) else None
        # Tesseract uses -1 for non-word blocks; preserve None instead of inventing confidence
        norm_conf: Optional[float] = None
        if raw_conf is not None and raw_conf >= 0.0:
            norm_conf = round(min(100.0, raw_conf) / 100.0, 4)

        left = int(lefts[idx]) if idx < len(lefts) else 0
        top = int(tops[idx]) if idx < len(tops) else 0
        width = int(widths[idx]) if idx < len(widths) else 0
        height = int(heights[idx]) if idx < len(heights) else 0
        block_num = int(blocks[idx]) if idx < len(blocks) else 0
        par_num = int(pars[idx]) if idx < len(pars) else 0
        line_num = int(lines_num[idx]) if idx < len(lines_num) else 0

        word_item = {
            "text": token,
            "confidence": norm_conf,
            "bbox": _normalize_box(left, top, width, height, img_width, img_height),
            "pixel_bbox": {"left": left, "top": top, "width": width, "height": height},
            "block_num": block_num,
            "par_num": par_num,
            "line_num": line_num,
        }
        words.append(word_item)

        key = (block_num, par_num, line_num)
        line_groups.setdefault(key, []).append(word_item)

    lines: List[Dict[str, Any]] = []
    for (block_num, par_num, line_num), group in line_groups.items():
        min_left = min(w["pixel_bbox"]["left"] for w in group)
        min_top = min(w["pixel_bbox"]["top"] for w in group)
        max_right = max(w["pixel_bbox"]["left"] + w["pixel_bbox"]["width"] for w in group)
        max_bottom = max(w["pixel_bbox"]["top"] + w["pixel_bbox"]["height"] for w in group)
        line_confs = [w["confidence"] for w in group if w["confidence"] is not None]
        line_conf = round(sum(line_confs) / len(line_confs), 4) if line_confs else None

        lines.append(
            {
                "text": " ".join(w["text"] for w in group),
                "confidence": line_conf,
                "bbox": _normalize_box(
                    min_left,
                    min_top,
                    max(0, max_right - min_left),
                    max(0, max_bottom - min_top),
                    img_width,
                    img_height,
                ),
                "block_num": block_num,
                "par_num": par_num,
                "line_num": line_num,
                "word_count": len(group),
                # Keep each observed token's score alongside the line average.
                "wordEvidence": [
                    {"text": w["text"], "confidence": w["confidence"]} for w in group
                ],
            }
        )

    return words, lines
