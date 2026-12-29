"""
Unit & Flask API tests for NetQ Check Python + OpenCV preprocessing backend.
"""

import io
import os
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from app import app
from auth_service import DEMO_PERSONAS, issue_session_token
from image_processor import ImageValidationError, preprocess_label_image


def make_synthetic_label(width: int = 800, height: int = 500, low_contrast: bool = False) -> bytes:
    bg = 210 if low_contrast else 245
    fg = 175 if low_contrast else 25
    img = np.full((height, width, 3), bg, dtype=np.uint8)
    cv2.putText(img, "MRP Rs. 95.00", (40, 140), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (fg, fg, fg), 3)
    cv2.putText(img, "Net Weight: 200 g", (40, 240), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (fg, fg, fg), 2)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


class TestOpenCVBackend(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        token = issue_session_token(
            {
                "uid": DEMO_PERSONAS["INSPECTOR"]["uid"],
                "email": DEMO_PERSONAS["INSPECTOR"]["email"],
                "displayName": DEMO_PERSONAS["INSPECTOR"]["displayName"],
                "role": "INSPECTOR",
            }
        )
        self.auth_headers = {"Authorization": f"Bearer {token}"}

    def test_health_endpoint(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertIn("opencvVersion", data)
        self.assertIn("pythonVersion", data)

    def test_ephemeral_storage_warning_contract(self):
        for value, expected in [("true", True), ("false", False)]:
            with patch.dict(os.environ, {"NETQ_EPHEMERAL_STORAGE": value}):
                self.assertEqual(self.client.get("/health").get_json()["ephemeralStorage"], expected)
                self.assertEqual(self.client.get("/api/auth/me").get_json()["ephemeralStorage"], expected)
                self.assertEqual(self.client.get("/api/auth/me", headers=self.auth_headers).get_json()["ephemeralStorage"], expected)

    def test_preprocess_preserves_aspect_ratio_and_returns_png(self):
        raw = make_synthetic_label(800, 400)
        resp = self.client.post(
            "/preprocess",
            data={"image": (io.BytesIO(raw), "label.png")},
            headers=self.auth_headers,
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, "image/png")
        self.assertIn("X-OpenCV-Version", resp.headers)
        out_w = int(resp.headers["X-Preprocess-Width"])
        out_h = int(resp.headers["X-Preprocess-Height"])
        self.assertAlmostEqual(out_w / out_h, 800 / 400, places=2)

    def test_preprocess_missing_file_returns_400(self):
        resp = self.client.post(
            "/preprocess",
            data={},
            headers=self.auth_headers,
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["code"], "MISSING_IMAGE")

    def test_preprocess_invalid_bytes_returns_400(self):
        resp = self.client.post(
            "/preprocess",
            data={"image": (io.BytesIO(b"not-an-image"), "bad.png")},
            headers=self.auth_headers,
            content_type="multipart/form-data",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["code"], "INVALID_IMAGE")

    def test_low_contrast_triggers_adaptive_threshold(self):
        raw = make_synthetic_label(1200, 800, low_contrast=True)
        res = preprocess_label_image(raw, "low.png")
        self.assertTrue(res.metadata["thresholdApplied"])
        self.assertIn("adaptive_threshold", res.metadata["pipeline"])

    def test_empty_payload_raises_validation_error(self):
        with self.assertRaises(ImageValidationError):
            preprocess_label_image(b"", "empty.png")

    def test_large_and_blurred_images_and_correlation_ids(self):
        import cv2
        import numpy as np
        from unittest.mock import patch

        # Large valid image (> 1800px) downscaled smoothly without error
        large = make_synthetic_label(2800, 2000)
        res_large = preprocess_label_image(large, "large.png")
        self.assertEqual(res_large.metadata["resizeMode"], "downscale_area")
        self.assertLessEqual(max(res_large.metadata["processedWidth"], res_large.metadata["processedHeight"]), 1800)

        # Blurred label image preprocessed safely without raising
        arr = np.full((600, 900, 3), 235, dtype=np.uint8)
        cv2.putText(arr, "Net Qty: 200 g", (40, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (40, 40, 40), 3)
        blurred = cv2.GaussianBlur(arr, (15, 15), 4.0)
        ok, buf = cv2.imencode(".png", blurred)
        self.assertTrue(ok)
        res_blur = preprocess_label_image(buf.tobytes(), "blurred.png")
        self.assertGreater(res_blur.metadata["processedWidth"], 0)

        # Oversize (>10 MB) and >12000px edge rejected as 400 ImageValidationError
        with self.assertRaises(ImageValidationError):
            preprocess_label_image(b"x" * (10 * 1024 * 1024 + 1), "huge.png")

        # Correlation ID echoed & structured 500 error logging payload works without leaks
        resp = self.client.get("/health", headers={"X-Request-Id": "REQ-PHASE1-TEST"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("X-Request-Id"), "REQ-PHASE1-TEST")

        with patch("app.normalize_extracted_data", side_effect=RuntimeError("boom-secret-check")):
            err_resp = self.client.post(
                "/ocr/normalize",
                json={"declarations": {}},
                headers={**self.auth_headers, "X-Request-Id": "REQ-ERR-CHECK"},
            )
            self.assertEqual(err_resp.status_code, 500)
            body = err_resp.get_json()
            self.assertEqual(body["code"], "INTERNAL_ERROR")
            self.assertEqual(body["requestId"], "REQ-ERR-CHECK")
            self.assertTrue(str(body.get("errorId", "")).startswith("ERR-"))
            self.assertNotIn("boom-secret-check", body["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
