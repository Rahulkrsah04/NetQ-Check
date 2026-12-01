"""
NetQ Check — Phase 10C Benchmark (Python OCR 10B.3 + Python Declaration Parser 10C)
Evaluates all 6 real benchmark images + multi-image fusion per product group without
modifying ground-truth.draft.json.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ocr import PythonOcrEngine
from parser import ALL_DECLARATION_FIELDS, fuse_multi_image_declarations, parse_ocr_declarations

REPO_ROOT = Path(__file__).resolve().parent.parent
GT_PATH = REPO_ROOT / "benchmarks" / "ocr-corpus" / "ground-truth.draft.json"
OUT_PATH = REPO_ROOT / "benchmarks" / "ocr-corpus" / "results" / "python-parser-10c-benchmark.json"


def main() -> int:
    engine = PythonOcrEngine()
    health = engine.get_health()
    if not health.get("tesseract_installed"):
        print("BENCHMARK_SKIPPED: Tesseract executable is not installed.")
        return 2

    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    per_image = []
    per_product = []

    for prod in gt["products"]:
        prod_scans = []
        for img in prod["images"]:
            img_path = REPO_ROOT / "benchmarks" / "ocr-corpus" / img["file"]
            ocr_payload, status = engine.extract_from_bytes(img_path.read_bytes(), filename=img_path.name)
            parsed = parse_ocr_declarations(
                ocr_payload.get("raw_text", ""),
                lines=ocr_payload.get("lines", []),
                source_image_id=img["imageId"],
                source_image_type="Front Label" if img.get("panelType") == "front" else "Back Label",
            )
            prod_scans.append(
                {
                    "sourceImageId": img["imageId"],
                    "sourceImageType": "Front Label" if img.get("panelType") == "front" else "Back Label",
                    "extractedData": parsed,
                }
            )

            extracted_summary = {
                k: {
                    "value": parsed[k]["value"],
                    "status": parsed[k]["status"],
                    "confidence": parsed[k]["confidence"],
                    "manualVerificationRequired": parsed[k]["manualVerificationRequired"],
                    "hasBbox": parsed[k]["boundingBox"] is not None,
                }
                for k in ALL_DECLARATION_FIELDS
                if parsed[k]["value"] is not None or parsed[k]["rejectedAsNoise"]
            }
            per_image.append(
                {
                    "imageId": img["imageId"],
                    "productGroupId": prod["productGroupId"],
                    "ocrStatus": status,
                    "appliedRotation": ocr_payload.get("image_metadata", {}).get("orientation", {}).get("appliedRotation"),
                    "extractedFieldsCount": sum(1 for k in ALL_DECLARATION_FIELDS if parsed[k]["value"] is not None),
                    "extracted": extracted_summary,
                }
            )

        fused = fuse_multi_image_declarations(prod_scans)
        per_product.append(
            {
                "productGroupId": prod["productGroupId"],
                "hasConflicts": fused["hasConflicts"],
                "conflicts": fused["conflicts"],
                "unifiedFields": {
                    k: {
                        "value": fused["unifiedData"][k]["value"],
                        "status": fused["unifiedData"][k]["status"],
                        "sourceImageId": fused["unifiedData"][k]["sourceImageId"],
                        "manualVerificationRequired": fused["unifiedData"][k]["manualVerificationRequired"],
                    }
                    for k in ALL_DECLARATION_FIELDS
                    if fused["unifiedData"][k]["value"] is not None
                },
            }
        )

    report = {
        "phase": "10C",
        "preliminary": True,
        "note": "Preliminary 6-image evaluation combining Phase 10B.3 OCR and Phase 10C Python declaration parser.",
        "imagesEvaluated": len(per_image),
        "perImage": per_image,
        "perProductFusion": per_product,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
