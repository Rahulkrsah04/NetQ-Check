"""
Unit & Flask API tests for NetQ Check Python OCR Engine (Phase 10B).
"""

import io
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from app import app
from auth_service import DEMO_PERSONAS, issue_session_token
from ocr import (
    PythonOcrEngine,
    compute_ocr_confidence,
    extract_words_and_lines,
    map_bbox_to_original,
    should_accept_rotation,
)


def make_text_image(text_lines, width=900, height=320) -> bytes:
    img = np.full((height, width, 3), 255, dtype=np.uint8)
    y = 90
    for line in text_lines:
        cv2.putText(img, line, (40, y), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (15, 15, 15), 3)
        y += 85
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def make_blank_image(width=400, height=200) -> bytes:
    img = np.full((height, width, 3), 245, dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


class TestPythonOcrEngine(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.engine = PythonOcrEngine()
        token = issue_session_token(
            {
                "uid": DEMO_PERSONAS["INSPECTOR"]["uid"],
                "email": DEMO_PERSONAS["INSPECTOR"]["email"],
                "displayName": DEMO_PERSONAS["INSPECTOR"]["displayName"],
                "role": "INSPECTOR",
            }
        )
        self.auth_headers = {"Authorization": f"Bearer {token}"}

    def test_tesseract_availability_and_health_endpoint(self):
        resp = self.client.get("/ocr/health")
        data = resp.get_json()
        self.assertIn(resp.status_code, (200, 503))
        self.assertEqual(data["engine"], "pytesseract")
        self.assertIn("tesseract_installed", data)
        if data["tesseract_installed"]:
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(data["status"], "ok")
            self.assertIsNotNone(data["tesseract_version"])

    def test_missing_tesseract_executable_handled_gracefully(self):
        with patch("ocr.engine.resolve_tesseract_executable", return_value=None):
            health = self.engine.get_health()
            self.assertEqual(health["status"], "unavailable")
            self.assertFalse(health["tesseract_installed"])

            raw = make_text_image(["MRP Rs. 95.00"])
            payload, status = self.engine.extract_from_bytes(raw, "label.png")
            self.assertEqual(status, 503)
            self.assertFalse(payload["success"])
            self.assertTrue(len(payload["errors"]) > 0)

    def test_confidence_and_bbox_extraction_from_data_dict(self):
        sample_dict = {
            "text": ["", "MRP", "Rs.", "95.00", ""],
            "conf": ["-1", "92", "88", "96", "-1"],
            "left": [0, 100, 220, 310, 0],
            "top": [0, 50, 50, 50, 0],
            "width": [1000, 100, 70, 120, 0],
            "height": [500, 40, 40, 40, 0],
            "block_num": [0, 1, 1, 1, 0],
            "par_num": [0, 1, 1, 1, 0],
            "line_num": [0, 1, 1, 1, 0],
        }
        words, lines = extract_words_and_lines(sample_dict, 1000, 500)
        self.assertEqual(len(words), 3)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["text"], "MRP Rs. 95.00")
        self.assertAlmostEqual(words[0]["bbox"]["x"], 10.0, places=2)
        self.assertAlmostEqual(words[0]["bbox"]["y"], 10.0, places=2)
        mean_conf = compute_ocr_confidence(words)
        self.assertAlmostEqual(mean_conf, 0.92, places=3)

        # Missing confidences must stay None, never invented
        self.assertIsNone(compute_ocr_confidence([{"text": "x", "confidence": None}]))

    def test_valid_image_and_multiple_images_via_api(self):
        health = self.engine.get_health()
        if not health["tesseract_installed"]:
            self.skipTest("Tesseract binary not installed in this environment")

        img1 = make_text_image(["MRP Rs. 95.00", "Net Weight: 200 g"])
        img2 = make_text_image(["Everest Turmeric Powder", "Mfg Date: 09/2026"])

        for idx, raw in enumerate((img1, img2), start=1):
            resp = self.client.post(
                "/ocr/extract",
                data={"image": (io.BytesIO(raw), f"label_{idx}.png"), "language": "eng", "psm": "6"},
                headers=self.auth_headers,
                content_type="multipart/form-data",
            )
            self.assertEqual(resp.status_code, 200)
            payload = resp.get_json()
            self.assertTrue(payload["success"])
            self.assertEqual(payload["engine"], "pytesseract")
            self.assertEqual(payload["language"], "eng")
            self.assertTrue(len(payload["raw_text"]) > 0)
            self.assertTrue(len(payload["words"]) > 0)
            self.assertTrue(len(payload["lines"]) > 0)
            self.assertIsNotNone(payload["confidence"])
            self.assertIn("processedWidth", payload["image_metadata"])

    def test_empty_ocr_output_returns_clean_structure(self):
        health = self.engine.get_health()
        if not health["tesseract_installed"]:
            self.skipTest("Tesseract binary not installed in this environment")

        blank = make_blank_image()
        resp = self.client.post(
            "/ocr/extract",
            data={"image": (io.BytesIO(blank), "blank.png")},
            headers=self.auth_headers,
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["raw_text"], "")
        self.assertEqual(payload["words"], [])
        self.assertIsNone(payload["confidence"])

    def test_api_error_handling_invalid_image_missing_file_bad_psm(self):
        resp_missing = self.client.post(
            "/ocr/extract",
            data={},
            headers=self.auth_headers,
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_missing.status_code, 400)
        self.assertFalse(resp_missing.get_json()["success"])

        resp_bad_psm = self.client.post(
            "/ocr/extract",
            data={"image": (io.BytesIO(make_blank_image()), "a.png"), "psm": "99"},
            headers=self.auth_headers,
            content_type="multipart/form-data",
        )
        self.assertEqual(resp_bad_psm.status_code, 400)
        self.assertFalse(resp_bad_psm.get_json()["success"])

        resp_bad_img = self.client.post(
            "/ocr/extract",
            data={"image": (io.BytesIO(b"corrupt-bytes"), "bad.png")},
            headers=self.auth_headers,
            content_type="multipart/form-data",
        )
        self.assertIn(resp_bad_img.status_code, (400, 503))
        self.assertFalse(resp_bad_img.get_json()["success"])

    def test_bbox_coordinate_mapping_preserves_original_frame(self):
        box = {"x": 10.0, "y": 20.0, "width": 30.0, "height": 15.0}
        self.assertEqual(map_bbox_to_original(box, 0), box)
        # 90 CW: ox = y, oy = 100 - (x + w), ow = h, oh = w
        b90 = map_bbox_to_original(box, 90)
        self.assertEqual(b90, {"x": 20.0, "y": 60.0, "width": 15.0, "height": 30.0})
        # 180 CW: ox = 100 - (x + w), oy = 100 - (y + h)
        b180 = map_bbox_to_original(box, 180)
        self.assertEqual(b180, {"x": 60.0, "y": 65.0, "width": 30.0, "height": 15.0})
        # 270 CW: ox = 100 - (y + h), oy = x, ow = h, oh = w
        b270 = map_bbox_to_original(box, 270)
        self.assertEqual(b270, {"x": 65.0, "y": 10.0, "width": 15.0, "height": 30.0})

    def test_rotation_acceptance_gate_prevents_noisy_flips(self):
        self.assertFalse(should_accept_rotation(30.0, 90, 35.0))
        self.assertFalse(should_accept_rotation(0.0, 90, 8.0))
        self.assertTrue(should_accept_rotation(40.0, 90, 120.0))
        self.assertTrue(should_accept_rotation(0.0, 180, 15.0))

    def test_rotated_label_auto_orientation_recovery(self):
        health = self.engine.get_health()
        if not health["tesseract_installed"]:
            self.skipTest("Tesseract binary not installed in this environment")

        upright = make_text_image(["MRP Rs. 95.00", "Net Quantity: 200 g", "Patanjali Foods"])
        arr = np.frombuffer(upright, dtype=np.uint8)
        mat = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        # Rotate 270 CW (= 90 CCW) so 90 CW restores upright
        rot_mat = cv2.rotate(mat, cv2.ROTATE_90_COUNTERCLOCKWISE)
        ok, buf = cv2.imencode(".png", rot_mat)
        self.assertTrue(ok)
        orig_h, orig_w = rot_mat.shape[:2]

        payload, status = self.engine.extract_from_bytes(buf.tobytes(), "sideways.png")
        self.assertEqual(status, 200)
        self.assertTrue(payload["success"])
        self.assertEqual(payload["image_metadata"]["originalWidth"], orig_w)
        self.assertEqual(payload["image_metadata"]["originalHeight"], orig_h)
        self.assertEqual(payload["image_metadata"]["orientation"]["appliedRotation"], 90)
        self.assertIn("200", payload["raw_text"])

    def test_capi_fallback_and_structured_timing_metadata(self):
        health = self.engine.get_health()
        if not health["tesseract_installed"]:
            self.skipTest("Tesseract binary not installed in this environment")

        img = make_text_image(["MRP Rs. 95.00", "Net Quantity: 200 g"])
        # 1. Verify fallback to pytesseract subprocess when C API returns None
        with patch("ocr.engine.extract_words_and_lines_capi", return_value=None):
            payload, status = self.engine.extract_from_bytes(img, "fallback.png", scan_id="SCAN-T11", image_id="IMG-T11")
            self.assertEqual(status, 200)
            self.assertTrue(payload["success"])
            self.assertIn("95.00", payload["raw_text"])
            timings = payload["image_metadata"].get("timings", {})
            self.assertEqual(timings.get("ocrWorkerMode"), "pytesseract_subprocess")
            self.assertGreater(timings.get("tesseractCalls", 0), 0)
            self.assertIn("preprocessMs", timings)
            self.assertIn("ocrExecTotalMs", timings)
            self.assertIn("totalExtractMs", timings)

    def test_low_res_mobile_upscale_and_roi_recovery_helpers(self):
        from image_processor import compute_target_dimensions
        from ocr.roi_recovery import merge_dense_psm6_lines, needs_dot_matrix_recovery

        w, h, resized, mode = compute_target_dimensions(768, 1024)
        self.assertTrue(resized)
        self.assertEqual(mode, "upscale_cubic")
        self.assertEqual((w, h), (1350, 1800))

        # Already crisp >=1350px image stays untouched
        w2, h2, resized2, mode2 = compute_target_dimensions(1152, 1536)
        self.assertFalse(resized2)
        self.assertEqual((w2, h2, mode2), (1152, 1536, "none"))

        merged = merge_dense_psm6_lines(
            [{"text": "wec", "confidence": 0.3, "bbox": {"x": 40, "y": 48, "width": 5, "height": 2}}],
            [{"text": "18001804109 wecare@patanjalifoods.co.in", "confidence": 0.85, "bbox": {"x": 30, "y": 48, "width": 40, "height": 2}}],
        )
        self.assertTrue(any("wecare@patanjalifoods.co.in" in ln["text"] for ln in merged))

        # Sparse anchor labels with missing numeric values trigger ROI recovery; complete inline labels skip
        self.assertTrue(
            needs_dot_matrix_recovery(
                [
                    {"text": "Net Qty:", "bbox": {"x": 15, "y": 68, "width": 10, "height": 2}},
                    {"text": "MRP; USP:", "bbox": {"x": 15, "y": 80, "width": 12, "height": 2}},
                ]
            )
        )
        self.assertFalse(
            needs_dot_matrix_recovery(
                [
                    {"text": "Net Qty: 200 g", "bbox": {"x": 10, "y": 20, "width": 30, "height": 3}},
                    {"text": "MRP: Rs. 55.00 Mfg 08/08/26 Exp 08/08/27", "bbox": {"x": 10, "y": 30, "width": 50, "height": 3}},
                ]
            )
        )

    def test_tiny_crop_safety_and_upside_down_front_label_orientation(self):
        import numpy as np
        from ocr.orientation import score_ocr_readability, should_accept_rotation
        from ocr.roi_recovery import recover_dot_matrix_regions

        # Narrow 2x36 strip must never be sent to OCR execution
        tiny_strip = np.full((36, 2), 255, dtype=np.uint8)
        called = {"count": 0}

        def _fake_ocr(_img, _psm):
            called["count"] += 1
            return [], []

        out = recover_dot_matrix_regions(
            tiny_strip,
            [{"text": "Net Qty:", "bbox": {"x": 10, "y": 20, "width": 10, "height": 5}}],
            _fake_ocr,
            scan_id="SCAN-TINY",
            image_id="IMG-TINY",
            image_type="Side Label",
        )
        self.assertEqual(out, [])
        self.assertEqual(called["count"], 0)

        # Low-confidence upside-down gibberish vs sparse upright front label words should accept 180 deg rotation
        s0 = score_ocr_readability(
            [
                {"text": "=e", "confidence": 0.45},
                {"text": "Bev", "confidence": 0.48},
                {"text": "SINMADIVAOS", "confidence": 0.42},
            ]
        )
        s180 = score_ocr_readability(
            [
                {"text": "Nutrela!", "confidence": 0.56},
                {"text": "SOYA", "confidence": 0.60},
                {"text": "CHUNKS", "confidence": 0.58},
            ]
        )
        self.assertGreater(s180, s0)
        self.assertTrue(should_accept_rotation(s0, 180, s180))


if __name__ == "__main__":
    unittest.main(verbosity=2)
