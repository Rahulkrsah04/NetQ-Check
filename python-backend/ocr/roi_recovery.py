"""
Targeted ROI & Multi-PSM Recovery Helpers for Two-Column & Dot-Matrix Package Labels.
Never fabricates field values; preserves authentic OCR text, line confidences, and
coordinates in upright image space before engine rotation remapping.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger("netq.ocr.roi")

STATUTORY_ANCHOR_RE = re.compile(
    r"(?:"
    r"\bnet\s*(?:qty|quantity|wt\.?|weight|vol\.?|volume)\b|"
    r"\bqty\s*:?|"
    r"\b(?:lot|batch)\s*no\b|"
    r"\b(?:pkg|mfg|mfd|packed|pkd)\s*\.?\s*date\b|"
    r"\b(?:use|se)?\s*by\s*date\b|"
    r"\bdate\s*:|"
    r"\bbest\s*before\b|"
    r"\bexp(?:iry)?\s*\.?\s*date\b|"
    r"\bm\.?\s*r\.?\s*p\.?\b|"
    r"\bu\.?\s*s\.?\s*p\.?\b|"
    r"\busp\b|"
    r"\bincl\.?\s*of\s*all\s*tax"
    r")",
    re.IGNORECASE,
)


def _norm_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def merge_dense_psm6_lines(
    primary_lines: List[Dict[str, Any]],
    dense_lines: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Append cohesive multi-token / statutory lines recovered by --psm 6 when --psm 11
    fragments dense blocks (emails, helplines, addresses, declarations).
    Preserves every line's genuine OCR text, confidence, and upright bbox.
    """
    if not dense_lines:
        return list(primary_lines)

    existing_keys = {_norm_key(ln.get("text", "")) for ln in primary_lines}
    merged = list(primary_lines)

    interesting_re = re.compile(
        r"@|1[89]00|\d{2}[\/.\-]\d{2}[\/.\-]\d{2,4}|\b(?:rs\.?|inr|mrp|usp|net|qty|pkg|use\s*by|best\s*before|patanjali|limited|ltd|pvt|chambers|mumbai|road|indore|haldia|care|contact|foods)\b|₹|\d+\s*(?:g|kg|ml|l)\b",
        re.IGNORECASE,
    )

    for dln in dense_lines:
        txt = (dln.get("text") or "").strip()
        if len(txt) < 4:
            continue
        k = _norm_key(txt)
        if not k:
            continue
        if k in existing_keys:
            # A second OCR pass can recognize the same printed text more
            # confidently. Keep its real word scores for exact-value scoring
            # instead of discarding them with duplicate raw transcript lines.
            def normalized_text(row):
                return " ".join(str(row.get("text") or "").lower().split())
            dbox = dln.get("bbox") or {}
            for primary in merged:
                pbox = primary.get("bbox") or {}
                if (
                    normalized_text(primary) == normalized_text(dln)
                    and pbox and dbox
                    and abs(float(pbox.get("x", 0)) - float(dbox.get("x", 0))) <= 3
                    and abs(float(pbox.get("y", 0)) - float(dbox.get("y", 0))) <= 2.2
                ):
                    primary.setdefault("alternateReadings", []).append({
                        "text": txt, "confidence": dln.get("confidence"),
                        "wordEvidence": dln.get("wordEvidence") or [],
                    })
                    break
            continue

        # Accept cohesive multi-word lines or high-value statutory/contact patterns
        tokens = [t for t in txt.split() if len(re.sub(r"[^a-zA-Z0-9]", "", t)) >= 2]
        conf = float(dln.get("confidence") or 0.0)
        is_valuable = bool(interesting_re.search(txt))
        if (len(tokens) >= 2 and (conf >= 0.35 or is_valuable)) or (is_valuable and conf >= 0.30):
            # Avoid duplicating exact single substring matches inside primary lines at same y
            dy = float((dln.get("bbox") or {}).get("y", 0.0))
            same_row_dup = any(
                abs(float((pln.get("bbox") or {}).get("y", -999.0)) - dy) < 2.2
                and (k in _norm_key(pln.get("text", "")) or _norm_key(pln.get("text", "")) == k)
                for pln in primary_lines
            )
            if not same_row_dup:
                merged.append(dict(dln))
                existing_keys.add(k)

    return merged


def needs_dot_matrix_recovery(lines: List[Dict[str, Any]]) -> bool:
    """
    Determine whether an image shows statutory declaration anchors (Net Qty, Pkg Date,
    Use by Date, MRP, USP) while still missing readable quantity, price, or date pairs.
    Skips clean standard-printed images with zero latency penalty.
    """
    if not lines:
        return False
    anchor_hits = [ln for ln in lines if STATUTORY_ANCHOR_RE.search(ln.get("text") or "")]
    if len(anchor_hits) < 2:
        return False

    full_text = "\n".join(ln.get("text") or "" for ln in lines)
    has_qty = bool(
        re.search(
            r"(?:net\s*(?:qty|quantity|wt)|qty)\s*[:\-]?\s*\d+(?:\.\d+)?\s*(?:g|kg|gm|ml|l)\b",
            full_text,
            re.IGNORECASE,
        )
    )
    has_mrp = bool(
        re.search(
            r"(?:m\.?\s*r\.?\s*p\.?|incl\.?\s*of\s*all\s*tax(?:es)?)\s*[:\-]?\s*(?:rs\.?|₹|inr)?\s*\d+(?:\.\d{1,2})?",
            full_text,
            re.IGNORECASE,
        )
    )
    date_matches = re.findall(r"\b\d{2}[\/.\-]\d{2}(?:[\/.\-]\d{2,4})?\b", full_text)
    return not (has_qty and has_mrp and len(date_matches) >= 2)


def _cluster_anchor_lines(lines: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    all_anchors = [ln for ln in lines if STATUTORY_ANCHOR_RE.search(ln.get("text") or "") and ln.get("bbox")]
    # Strictly prefer compact label-column lines (<24% width) so cross-column merged psm=6 lines
    # cannot stretch anchor x-bounds over the adjacent value column.
    compact = [ln for ln in all_anchors if float(ln["bbox"].get("width", 100.0)) <= 24.0]
    anchors = compact if len(compact) >= 2 else all_anchors
    if not anchors:
        return []
    anchors.sort(key=lambda ln: float(ln["bbox"].get("y", 0.0)))
    clusters: List[List[Dict[str, Any]]] = [[anchors[0]]]
    for ln in anchors[1:]:
        prev_bottom = max(
            float(x["bbox"].get("y", 0.0)) + float(x["bbox"].get("height", 0.0))
            for x in clusters[-1]
        )
        curr_y = float(ln["bbox"].get("y", 0.0))
        if curr_y - prev_bottom <= 12.0:
            clusters[-1].append(ln)
        else:
            clusters.append([ln])
    return [c for c in clusters if len(c) >= 2]


def _extract_value_column_box(
    band: np.ndarray,
    ax0_px: int,
    ax1_px: int,
) -> Optional[Tuple[int, int, int, int]]:
    bh_img, bw_img = band.shape[:2]
    if bh_img < 20 or bw_img < 40:
        return None
    bh = cv2.morphologyEx(
        band,
        cv2.MORPH_BLACKHAT,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)),
    )
    _, bw = cv2.threshold(bh, 25, 255, cv2.THRESH_BINARY)
    kw = max(12, int(bw_img * 0.04))
    kh = max(4, int(bh_img * 0.03))
    grouped = cv2.dilate(bw, np.ones((kh, kw), np.uint8), iterations=2)
    contours, _ = cv2.findContours(grouped, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = [
        cv2.boundingRect(c)
        for c in contours
        if cv2.boundingRect(c)[2] >= 28 and cv2.boundingRect(c)[3] >= 10
    ]
    if not boxes:
        return None

    # Select text blocks situated predominantly outside the horizontal span of the label anchors
    anchor_mid = (ax0_px + ax1_px) / 2.0
    non_anchor = []
    for x, y, cw, ch in boxes:
        cx = x + cw / 2.0
        # Must not overlap heavily with the anchor label column
        overlap = max(0, min(x + cw, ax1_px) - max(x, ax0_px))
        if overlap < cw * 0.45 and abs(cx - anchor_mid) > max(20, (ax1_px - ax0_px) * 0.45):
            non_anchor.append((x, y, cw, ch))

    if not non_anchor:
        return None

    # Pick the value-column contours closest in size & not tiny border artifacts (exclude far-margin 2-char slivers)
    left_side = [b for b in non_anchor if (b[0] + b[2] / 2.0) < anchor_mid and b[2] >= 45]
    right_side = [b for b in non_anchor if (b[0] + b[2] / 2.0) >= anchor_mid and b[2] >= 45]
    if not left_side and not right_side:
        left_side = [b for b in non_anchor if (b[0] + b[2] / 2.0) < anchor_mid]
        right_side = [b for b in non_anchor if (b[0] + b[2] / 2.0) >= anchor_mid]
    chosen = right_side if sum(b[2] * b[3] for b in right_side) >= sum(b[2] * b[3] for b in left_side) else left_side

    vx0 = min(b[0] for b in chosen)
    vy0 = min(b[1] for b in chosen)
    vx1 = max(b[0] + b[2] for b in chosen)
    vy1 = max(b[1] + b[3] for b in chosen)
    return vx0, vy0, vx1 - vx0, vy1 - vy0


def _map_roi_lines_to_image(
    roi_lines: List[Dict[str, Any]],
    *,
    crop_x0: int,
    crop_y0: int,
    crop_w: int,
    crop_h: int,
    scale: float,
    border: int,
    img_w: int,
    img_h: int,
) -> List[Dict[str, Any]]:
    mapped: List[Dict[str, Any]] = []
    padded_w = max(1, int(round(crop_w * scale)) + 2 * border)
    padded_h = max(1, int(round(crop_h * scale)) + 2 * border)
    for ln in roi_lines:
        txt = (ln.get("text") or "").strip()
        if not txt:
            continue
        b = ln.get("bbox") or {}
        # Convert padded ROI % back to upright crop pixels
        rx = (float(b.get("x", 0.0)) / 100.0) * padded_w - border
        ry = (float(b.get("y", 0.0)) / 100.0) * padded_h - border
        rw = (float(b.get("width", 0.0)) / 100.0) * padded_w
        rh = (float(b.get("height", 0.0)) / 100.0) * padded_h

        gx = crop_x0 + max(0.0, rx) / scale
        gy = crop_y0 + max(0.0, ry) / scale
        gw = max(1.0, rw / scale)
        gh = max(1.0, rh / scale)

        mapped.append(
            {
                "text": txt,
                "confidence": float(ln.get("confidence") or 0.0),
                "bbox": {
                    "x": round(max(0.0, min(100.0, (gx / img_w) * 100.0)), 2),
                    "y": round(max(0.0, min(100.0, (gy / img_h) * 100.0)), 2),
                    "width": round(max(0.1, min(100.0, (gw / img_w) * 100.0)), 2),
                    "height": round(max(0.1, min(100.0, (gh / img_h) * 100.0)), 2),
                },
                "source": "dot_matrix_roi",
                "wordEvidence": ln.get("wordEvidence") or [],
            }
        )
    return mapped


def recover_dot_matrix_regions(
    src_gray: np.ndarray,
    lines: List[Dict[str, Any]],
    run_ocr_fn: Callable[[np.ndarray, int], Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]],
    *,
    scan_id: str = "",
    image_id: str = "",
    image_type: str = "",
) -> List[Dict[str, Any]]:
    """
    Detect neighboring value columns next to statutory anchor clusters and run
    fast MORPH_BLACKHAT dot-matrix enhancement on small ROI crops.
    Returns recovered ROI lines in upright coordinates (without mutating or fabricating text).
    """
    if src_gray is None or src_gray.size == 0:
        return []
    img_h, img_w = src_gray.shape[:2]
    if img_h < 20 or img_w < 20:
        logger.warning(
            "ROI_SKIPPED_SMALL_SOURCE scanId=%s imageId=%s imageType=%s dims=%sx%s",
            scan_id or "-",
            image_id or "-",
            image_type or "-",
            img_w,
            img_h,
        )
        return []
    clusters = _cluster_anchor_lines(lines)
    if not clusters:
        return []

    all_recovered: List[Dict[str, Any]] = []
    seen_texts = set()

    for cluster in clusters[:2]:
        ay0 = min(float(ln["bbox"].get("y", 0.0)) for ln in cluster)
        ay1 = max(float(ln["bbox"].get("y", 0.0)) + float(ln["bbox"].get("height", 0.0)) for ln in cluster)
        ax0 = min(float(ln["bbox"].get("x", 0.0)) for ln in cluster)
        ax1 = max(float(ln["bbox"].get("x", 0.0)) + float(ln["bbox"].get("width", 0.0)) for ln in cluster)

        has_qty_anchor = any(re.search(r"qty|quantity", ln.get("text", ""), re.IGNORECASE) for ln in cluster)
        pad_up_pct = 2.5 if has_qty_anchor else 4.5
        band_y0 = int(max(0, round(((ay0 - pad_up_pct) / 100.0) * img_h)))
        band_y1 = int(min(img_h, round(((ay1 + 3.0) / 100.0) * img_h)))
        band_x0 = int(max(0, round((max(2.0, ax0 - 45.0) / 100.0) * img_w)))
        band_x1 = int(min(img_w, round((min(98.0, ax1 + 50.0) / 100.0) * img_w)))

        band = src_gray[band_y0:band_y1, band_x0:band_x1]
        col_box = _extract_value_column_box(
            band,
            int(round((ax0 / 100.0) * img_w)) - band_x0,
            int(round((ax1 / 100.0) * img_w)) - band_x0,
        )
        if not col_box:
            continue

        vx, vy, vw, vh = col_box
        pad = 8
        crop_x0 = band_x0 + max(0, vx - pad)
        crop_y0 = band_y0 + max(0, vy - pad)
        crop_x1 = band_x0 + min(band.shape[1], vx + vw + pad)
        crop_y1 = band_y0 + min(band.shape[0], vy + vh + pad)
        sub = src_gray[crop_y0:crop_y1, crop_x0:crop_x1]
        if sub.size == 0 or sub.shape[0] < 10 or sub.shape[1] < 20:
            logger.warning(
                "ROI_CROP_SKIPPED_TOO_SMALL scanId=%s imageId=%s imageType=%s source=%sx%s crop=(x=%s,y=%s,w=%s,h=%s)",
                scan_id or "-",
                image_id or "-",
                image_type or "-",
                img_w,
                img_h,
                crop_x0,
                crop_y0,
                max(0, crop_x1 - crop_x0),
                max(0, crop_y1 - crop_y0),
            )
            continue

        scale = max(
            min(3.0, max(1.5, 2200.0 / float(max(1, img_w)))),
            min(3.0, max(1.5, 680.0 / float(max(1, sub.shape[1])))),
        )
        up = cv2.resize(sub, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        border = 28
        up_b = cv2.copyMakeBorder(
            up, border, border, border, border, cv2.BORDER_CONSTANT, value=int(np.median(up))
        )
        if up_b.shape[0] < 16 or up_b.shape[1] < 16:
            continue
        logger.info(
            "ROI_CROP_OCR scanId=%s imageId=%s imageType=%s source=%sx%s crop=(x=%s,y=%s,w=%s,h=%s) ocrInput=%sx%s",
            scan_id or "-",
            image_id or "-",
            image_type or "-",
            img_w,
            img_h,
            crop_x0,
            crop_y0,
            int(sub.shape[1]),
            int(sub.shape[0]),
            int(up_b.shape[1]),
            int(up_b.shape[0]),
        )
        bh = cv2.morphologyEx(
            up_b,
            cv2.MORPH_BLACKHAT,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31)),
        )
        fg_std = np.clip(bh.astype(np.float32) * 3.2, 0, 255).astype(np.uint8)
        fg_faint = np.clip(bh.astype(np.float32) * 3.4, 0, 255).astype(np.uint8)

        variants = [
            ("close3_fg", 255 - cv2.morphologyEx(fg_std, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)), 4),
            ("blur3", 255 - cv2.GaussianBlur(fg_std, (3, 3), 0.7), 4),
            ("dil2x2", 255 - cv2.dilate(fg_faint, np.ones((2, 2), np.uint8)), 4),
        ]

        for _vname, img_var, psm_mode in variants:
            _, roi_lns = run_ocr_fn(img_var, psm_mode)
            mapped = _map_roi_lines_to_image(
                roi_lns,
                crop_x0=crop_x0,
                crop_y0=crop_y0,
                crop_w=sub.shape[1],
                crop_h=sub.shape[0],
                scale=scale,
                border=border,
                img_w=img_w,
                img_h=img_h,
            )
            for mln in mapped:
                nk = _norm_key(mln["text"])
                if nk and nk not in seen_texts:
                    seen_texts.add(nk)
                    all_recovered.append(mln)

    return all_recovered
