"""
Regression tests for OCR noise guards, partial emails, manual-edit re-normalization,
SQLite persistence value preservation, and real packaged-product label images.
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("NETQ_DB_PATH", str(Path(tempfile.mkdtemp(prefix="netq_10i_db_")) / "test_10i.db"))
os.environ.setdefault("NETQ_UPLOADS_DIR", str(Path(tempfile.mkdtemp(prefix="netq_10i_up_"))))

import app as flask_app_module
from auth_service import DEMO_PERSONAS, ensure_seed_users, issue_session_token
from compliance import evaluate_compliance
from database.db import DatabaseManager
from ocr import PythonOcrEngine
from parser import apply_manual_correction, fuse_multi_image_declarations, parse_ocr_declarations
from persistence_service import get_inspection


PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00"
    b"\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


class PdfAndOcrConsistencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        db = DatabaseManager(os.environ["NETQ_DB_PATH"])
        db.initialize()
        ensure_seed_users(db)
        cls.client = flask_app_module.app.test_client()
        token = issue_session_token(
            {
                "uid": DEMO_PERSONAS["INSPECTOR"]["uid"],
                "email": DEMO_PERSONAS["INSPECTOR"]["email"],
                "displayName": DEMO_PERSONAS["INSPECTOR"]["displayName"],
                "role": "INSPECTOR",
            }
        )
        cls.auth_headers = {"Authorization": f"Bearer {token}"}

    def test_01_clipped_lden_yellow_never_becomes_verified_product_name(self) -> None:
        raw_text = "LDEN YELLOW\nNet Quantity: 200 g"
        parsed = parse_ocr_declarations(raw_text)

        self.assertIsNone(parsed["productName"]["value"])
        self.assertIsNone(parsed["brand"]["value"])
        self.assertEqual(parsed["netQuantity"]["value"], "200 g")

        comp = evaluate_compliance(parsed, "FOOD_GROCERY")
        by_id = {c["ruleId"]: c for c in comp["assessments"]}
        self.assertEqual(by_id["REQ_02"]["status"], "FAIL")
        self.assertEqual(by_id["REQ_03"]["status"], "PASS")
        self.assertEqual(by_id["REQ_03"]["extractedValue"], "200 g")

    def test_02_partial_consumer_care_email_flagged_for_review_and_fails_req06(self) -> None:
        for partial in (
            "Consumer Care: care@everest",
            "Customer Care: @everestspices.com",
            "Customer Care: e@everestspices.com",
            "E-mail: care@dmart.c",
        ):
            parsed = parse_ocr_declarations(partial)
            care = parsed["consumerCare"]
            self.assertIsNotNone(care["value"], f"Expected partial value preserved for: {partial}")
            self.assertTrue(care["manualVerificationRequired"], f"Expected review flag for: {partial}")
            self.assertEqual(care["status"], "NEEDS_REVIEW")

            comp = evaluate_compliance(parsed, "FOOD_GROCERY")
            req06 = next(c for c in comp["assessments"] if c["ruleId"] == "REQ_06")
            self.assertEqual(req06["status"], "FAIL", f"Partial email must FAIL REQ_06: {partial}")

    def test_03_low_ocr_line_confidence_propagates_to_manual_review(self) -> None:
        parsed = parse_ocr_declarations(
            "Everest Turmeric Powder\nNet Qty: 200 g\nM.R.P.: Rs. 95.00 (Inclusive of all taxes)",
            lines=[
                {"text": "Everest Turmeric Powder", "confidence": 0.45, "bbox": {"x": 5, "y": 5, "width": 50, "height": 8}},
                {"text": "Net Qty: 200 g", "confidence": 0.52, "bbox": {"x": 5, "y": 20, "width": 30, "height": 5}},
                {"text": "M.R.P.: Rs. 95.00 (Inclusive of all taxes)", "confidence": 0.61, "bbox": {"x": 5, "y": 30, "width": 60, "height": 6}},
            ],
        )
        self.assertLess(parsed["productName"]["confidence"], 0.75)
        self.assertTrue(parsed["productName"]["manualVerificationRequired"])
        self.assertTrue(parsed["netQuantity"]["manualVerificationRequired"])
        self.assertTrue(parsed["mrp"]["manualVerificationRequired"])

    def test_04_manual_correction_renormalizes_and_persists_value_consistent_with_checks(self) -> None:
        # Start with OCR-extracted normalized 200 g, then manually correct to 1.5 kg
        declarations = {
            "productName": {
                "value": "Everest Turmeric Powder",
                "originalValue": "LDEN YELLOW",
                "normalizedValue": "Everest Turmeric Powder",
                "confidence": 0.92,
                "status": "MANUALLY_VERIFIED",
                "manualOverride": True,
                "isManualEdit": True,
                "manualVerificationRequired": False,
            },
            "netQuantity": {
                "value": "1.5 kg",
                "rawValue": "200g",
                "originalValue": "200g",
                "normalizedValue": "1.5 kg",
                "parsedDetails": {"rawValue": "200g", "canonicalUnit": "g", "valid": True},
                "confidence": 0.95,
                "status": "MANUALLY_VERIFIED",
                "manualOverride": True,
                "isManualEdit": True,
                "manualVerificationRequired": False,
            },
            "mrp": {
                "value": "₹95.00 (Inclusive of all taxes)",
                "originalValue": "₹95",
                "confidence": 0.90,
                "status": "MANUALLY_VERIFIED",
                "manualOverride": True,
                "isManualEdit": True,
                "manualVerificationRequired": False,
            },
        }
        eval_resp = self.client.post(
            "/compliance/evaluate",
            json={"declarations": declarations, "productCategory": "FOOD_GROCERY"},
            headers=self.auth_headers,
        )
        self.assertEqual(eval_resp.status_code, 200)
        assessed = eval_resp.get_json()
        # Manual correction 1.5 kg must re-normalize to 1500 g and trigger REQ_08 (USP required > 1 kg)
        self.assertEqual(assessed["normalizedData"]["netQuantity"]["normalizedValue"], "1500 g")
        req08 = next(c for c in assessed["checks"] if c["ruleId"] == "REQ_08")
        self.assertEqual(req08["status"], "FAIL")

        save_resp = self.client.post(
            "/api/inspections",
            data={
                "metadata": json.dumps(
                    {
                        "scan": {
                            "scanId": "SCAN-10I-CONSISTENCY",
                            "category": "FOOD_GROCERY",
                            "normalizedData": assessed["normalizedData"],
                        },
                        "product": {
                            "productId": "PRD-10I-001",
                            "name": "Everest Turmeric Powder",
                            "category": "FOOD_GROCERY",
                        },
                        "images": [{"imageId": "IMG-01", "imageType": "Front Label", "fileName": "front.png"}],
                        "declarations": assessed["normalizedData"],
                        "assessment": {
                            **assessed,
                            "assessmentId": "ASM-10I-CONSISTENCY",
                            "scanId": "SCAN-10I-CONSISTENCY",
                            "productId": "PRD-10I-001",
                        },
                    }
                ),
                "image_IMG-01": (io.BytesIO(PNG_1X1), "front.png", "image/png"),
            },
            headers=self.auth_headers,
            content_type="multipart/form-data",
        )
        self.assertEqual(save_resp.status_code, 201, save_resp.get_json())
        saved = save_resp.get_json()

        # Critical check: get_inspection / POST response declarations MUST carry .value consistent with checks
        self.assertEqual(saved["declarations"]["netQuantity"]["value"], "1500 g")
        self.assertEqual(saved["declarations"]["netQuantity"]["normalizedValue"], "1500 g")
        self.assertEqual(saved["declarations"]["netQuantity"]["originalValue"], "200g")
        self.assertEqual(saved["declarations"]["productName"]["value"], "Everest Turmeric Powder")
        self.assertEqual(saved["declarations"]["productName"]["originalValue"], "LDEN YELLOW")
        self.assertEqual(saved["declarations"]["mrp"]["value"], "95.00 INR")
        self.assertIsNone(saved["declarations"]["manufacturer"]["value"])

        reloaded = get_inspection("ASM-10I-CONSISTENCY")
        self.assertEqual(reloaded["declarations"]["netQuantity"]["value"], "1500 g")
        self.assertEqual(reloaded["declarations"]["mrp"]["value"], "95.00 INR")

    def test_05_real_packaged_images_pipeline_never_drops_summary_values(self) -> None:
        engine = PythonOcrEngine()
        if not engine.get_health().get("tesseract_installed"):
            self.skipTest("Tesseract binary unavailable")

        corpus_dir = Path(__file__).resolve().parent.parent / "benchmarks" / "ocr-corpus" / "multi-image" / "PRD-BENCH-001"
        images = sorted(corpus_dir.glob("*.webp"))
        if not images:
            self.skipTest("Benchmark images not found")

        parsed_list = []
        for idx, img_path in enumerate(images):
            ocr_res, code = engine.extract_from_bytes(img_path.read_bytes(), filename=img_path.name)
            self.assertEqual(code, 200)
            parsed = parse_ocr_declarations(
                ocr_res.get("raw_text", ""),
                lines=ocr_res.get("lines"),
                source_image_id=img_path.stem,
                source_image_type="Front Label" if idx == 0 else "Back Label",
            )
            parsed_list.append(
                {
                    "sourceImageId": img_path.stem,
                    "sourceImageType": "Front Label" if idx == 0 else "Back Label",
                    "extractedData": parsed,
                }
            )

        fused = fuse_multi_image_declarations(parsed_list)
        comp = evaluate_compliance(fused["unifiedData"], "FOOD_GROCERY")
        norm = comp["normalizedData"]
        req03 = next(c for c in comp["checks"] if c["ruleId"] == "REQ_03")
        # Summary declaration and detailed checklist MUST agree on Net Quantity 200 g
        self.assertEqual(norm["netQuantity"]["normalizedValue"], "200 g")
        self.assertEqual(req03["normalizedValue"], "200 g")
        # Low real-OCR line confidence propagates uncertainty accurately rather than overconfident PASS
        self.assertIn(req03["status"], ("PASS", "REVIEW"))
        if norm["netQuantity"]["confidence"] < 0.75 or norm["netQuantity"]["manualVerificationRequired"]:
            self.assertEqual(req03["status"], "REVIEW")
            self.assertTrue(req03["manualVerificationRequired"])

        # Also test PRD-BENCH-002 (Everest) — truncated color fragment never passes as Product Name
        bench2 = Path(__file__).resolve().parent.parent / "benchmarks" / "ocr-corpus" / "multi-image" / "PRD-BENCH-002"
        bench2_imgs = sorted(bench2.glob("*.webp"))
        if bench2_imgs:
            p2_list = []
            for idx, img_path in enumerate(bench2_imgs):
                ocr_res, code = engine.extract_from_bytes(img_path.read_bytes(), filename=img_path.name)
                self.assertEqual(code, 200)
                parsed = parse_ocr_declarations(
                    ocr_res.get("raw_text", ""),
                    lines=ocr_res.get("lines"),
                    source_image_id=img_path.stem,
                    source_image_type="Front Label" if idx == 0 else "Back Label",
                )
                p2_list.append(
                    {
                        "sourceImageId": img_path.stem,
                        "sourceImageType": "Front Label" if idx == 0 else "Back Label",
                        "extractedData": parsed,
                    }
                )
            fused2 = fuse_multi_image_declarations(p2_list)
            comp2 = evaluate_compliance(fused2["unifiedData"], "FOOD_GROCERY")
            prod_val2 = comp2["normalizedData"]["productName"]["value"] or ""
            self.assertNotIn("LDEN YELLOW", prod_val2.upper())

    def test_06_apply_manual_correction_from_rejected_or_missing_field_passes_compliance(self) -> None:
        parsed = parse_ocr_declarations("Product Name: LDEN YELLOW\nNet Quantity: 200 g")
        self.assertIsNone(parsed["productName"]["value"])
        self.assertEqual(parsed["productName"]["confidence"], 0.0)
        self.assertEqual(parsed["mrp"]["confidence"], 0.0)

        # Also test a rejected candidate carrying originalValue (e.g., from product noise filter)
        parsed["productName"]["originalValue"] = "JEERA - 200g"
        parsed["productName"]["rejectedAsNoise"] = True
        parsed["productName"] = apply_manual_correction(parsed["productName"], "DMart Premia Jeera")
        parsed["mrp"] = apply_manual_correction(parsed["mrp"], "₹95.00 (Inclusive of all taxes)")

        self.assertGreaterEqual(parsed["productName"]["confidence"], 0.85)
        self.assertGreaterEqual(parsed["mrp"]["confidence"], 0.85)
        self.assertEqual(parsed["productName"]["originalValue"], "JEERA - 200g")
        self.assertIsNone(parsed["mrp"]["originalValue"])

        comp = evaluate_compliance(parsed, "FOOD_GROCERY")
        by_id = {c["ruleId"]: c for c in comp["checks"]}
        self.assertEqual(by_id["REQ_02"]["status"], "PASS")
        self.assertEqual(by_id["REQ_04"]["status"], "PASS")
        self.assertEqual(comp["normalizedData"]["productName"]["value"], "DMart Premia Jeera")
        self.assertEqual(comp["normalizedData"]["mrp"]["normalizedValue"], "95.00 INR")


if __name__ == "__main__":
    unittest.main(verbosity=2)
