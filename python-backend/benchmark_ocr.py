"""
NetQ Check — Preliminary Python OCR vs JS Tesseract Baseline Benchmark (Phase 10B)
Reads benchmarks/ocr-corpus/ground-truth.draft.json (read-only) and evaluates
PythonOcrEngine on the 6 benchmark WEBP images.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from ocr import PythonOcrEngine

REPO_ROOT = Path(__file__).resolve().parent.parent
GT_PATH = REPO_ROOT / "benchmarks" / "ocr-corpus" / "ground-truth.draft.json"
JS_BASELINE_PATH = REPO_ROOT / "benchmarks" / "ocr-corpus" / "results" / "baseline-ocr-benchmark-2026-11-29T18-27-55-074Z.json"
PY_10B2_BASELINE_PATH = REPO_ROOT / "benchmarks" / "ocr-corpus" / "results" / "python-ocr-10b2-baseline.json"
PY_10B3_OUTPUT_PATH = REPO_ROOT / "benchmarks" / "ocr-corpus" / "results" / "python-ocr-10b3-benchmark.json"


def levenshtein(seq_a, seq_b) -> int:
    if len(seq_a) < len(seq_b):
        return levenshtein(seq_b, seq_a)
    if not seq_b:
        return len(seq_a)
    prev = list(range(len(seq_b) + 1))
    for i, ca in enumerate(seq_a):
        curr = [i + 1]
        for j, cb in enumerate(seq_b):
            ins = prev[j + 1] + 1
            dele = curr[j] + 1
            sub = prev[j] + (0 if ca == cb else 1)
            curr.append(min(ins, dele, sub))
        prev = curr
    return prev[-1]


def normalize_text(val: str) -> str:
    return re.sub(r"[^a-z0-9]", "", val.lower())


def main() -> int:
    engine = PythonOcrEngine()
    health = engine.get_health()
    print(f"Python OCR Health: {json.dumps(health)}")
    if not health.get("tesseract_installed"):
        print("BENCHMARK_SKIPPED: Tesseract executable is not installed.")
        return 2

    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    js_baseline = json.loads(JS_BASELINE_PATH.read_text(encoding="utf-8")) if JS_BASELINE_PATH.exists() else None
    py_10b2 = json.loads(PY_10B2_BASELINE_PATH.read_text(encoding="utf-8")) if PY_10B2_BASELINE_PATH.exists() else None
    py_10b2_by_id = {r["imageId"]: r for r in py_10b2.get("perImage", [])} if py_10b2 else {}

    image_results = []
    for prod in gt["products"]:
        for img in prod["images"]:
            img_path = REPO_ROOT / "benchmarks" / "ocr-corpus" / img["file"]
            raw_bytes = img_path.read_bytes()
            payload, status = engine.extract_from_bytes(raw_bytes, filename=img_path.name, language="eng")
            raw_text = payload.get("raw_text", "")
            norm_raw = normalize_text(raw_text)

            vis = img.get("visibleDeclarations", {})
            non_null_fields = {k: v for k, v in vis.items() if v is not None}

            # Evaluate whether ground-truth token substrings appear in raw OCR text
            # (Note: Phase 10B.3 measures raw OCR + orientation before Phase 10C Python parser)
            matched_tokens = 0
            matched_field_names = []
            for fname, val in non_null_fields.items():
                norm_gt = normalize_text(str(val))
                if norm_gt and norm_gt in norm_raw:
                    matched_tokens += 1
                    matched_field_names.append(fname)

            orient_meta = payload.get("image_metadata", {}).get("orientation", {})
            applied_rot = orient_meta.get("appliedRotation", 0)
            expected_rot = img.get("expectedRotation", 0)
            prev = py_10b2_by_id.get(img["imageId"], {})

            image_results.append(
                {
                    "imageId": img["imageId"],
                    "productGroupId": prod["productGroupId"],
                    "expectedRotation": expected_rot,
                    "appliedRotation": applied_rot,
                    "orientationMatched": applied_rot == expected_rot,
                    "orientationMethod": orient_meta.get("method"),
                    "osdConfidence": orient_meta.get("osdConfidence"),
                    "readabilityScore": orient_meta.get("readabilityScore"),
                    "baselineScore0": orient_meta.get("baselineScore0"),
                    "status": status,
                    "success": payload.get("success"),
                    "wordCount": len(payload.get("words", [])),
                    "lineCount": len(payload.get("lines", [])),
                    "confidence": payload.get("confidence"),
                    "latencyMs": payload.get("processing_time_ms"),
                    "nonNullGtFields": len(non_null_fields),
                    "gtSubstringsFoundInRawOcr": matched_tokens,
                    "matchedFields": matched_field_names,
                    "prev10b2Confidence": prev.get("confidence"),
                    "prev10b2GtSubstrings": prev.get("gtSubstringsFoundInRawOcr"),
                    "prev10b2LatencyMs": prev.get("latencyMs"),
                    "rawText": raw_text,
                    "rawTextPreview": raw_text[:120].replace("\n", " "),
                }
            )

    mean_latency = round(sum(r["latencyMs"] for r in image_results) / len(image_results), 2)
    confs = [r["confidence"] for r in image_results if r["confidence"] is not None]
    mean_conf = round(sum(confs) / len(confs), 4) if confs else None
    orient_correct = sum(1 for r in image_results if r["orientationMatched"])
    total_gt_fields = sum(r["nonNullGtFields"] for r in image_results)
    total_gt_hits = sum(r["gtSubstringsFoundInRawOcr"] for r in image_results)
    prev_gt_hits = sum(r.get("prev10b2GtSubstrings") or 0 for r in image_results)

    summary = {
        "phase": "10B.3",
        "preliminary": True,
        "note": "Preliminary 6-image benchmark (not a representative accuracy evaluation). Ground truth pending human verification; Phase 10C parser not yet applied.",
        "imagesEvaluated": len(image_results),
        "orientationCorrect": orient_correct,
        "orientationAccuracy": round(orient_correct / len(image_results), 4),
        "meanLatencyMs": mean_latency,
        "meanWordConfidence": mean_conf,
        "totalNonNullGtFields": total_gt_fields,
        "totalGtSubstringsFound": total_gt_hits,
        "prev10b2MeanLatencyMs": py_10b2.get("meanLatencyMs") if py_10b2 else None,
        "prev10b2MeanWordConfidence": py_10b2.get("meanWordConfidence") if py_10b2 else None,
        "prev10b2TotalGtSubstringsFound": prev_gt_hits if py_10b2 else None,
        "jsBaselineMeanLatencyMs": js_baseline.get("summary", {}).get("meanImageLatencyMs") if js_baseline else None,
        "perImage": image_results,
    }
    PY_10B3_OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    PY_10B3_OUTPUT_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "perImage"} | {
        "perImage": [{ik: iv for ik, iv in r.items() if ik != "rawText"} for r in image_results]
    }, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
