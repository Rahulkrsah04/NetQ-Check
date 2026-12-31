"""Regression tests for inspection persistence with inconsistent OCR image references."""
import base64
import tempfile
import unittest
from pathlib import Path

from compliance.assessment_engine import evaluate_compliance
from database.db import DatabaseManager
from database.repositories import UserRepository
from persistence_service import create_report_record, get_inspection, save_complete_inspection


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII="
)
REGION = {"x": 10, "y": 20, "width": 30, "height": 40}
ACTOR = {"userId": "QA-INSPECTOR", "userName": "QA Inspector", "userRole": "INSPECTOR"}


class InspectionImageReferenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = DatabaseManager(Path(self.tmp.name) / "test.sqlite3")
        self.db.initialize()
        self.uploads = Path(self.tmp.name) / "uploads"
        UserRepository(self.db).create_user({
            "uid": ACTOR["userId"], "display_name": ACTOR["userName"],
            "email": "qa@example.invalid", "role": "INSPECTOR",
        })

    def save(self, scan_id, declarations, *, upload=True):
        assessment = evaluate_compliance(declarations, "FOOD_BEVERAGE")
        assessment["assessmentId"] = f"ASM-{scan_id}"
        images = [
            {"imageId": "IMG-FRONT", "imageType": "Front Label"},
            {"imageId": "IMG-BACK", "imageType": "Back Label"},
        ] if upload else []
        files = {
            image["imageId"]: ("label.png", PNG, "image/png")
            for image in images
        }
        payload = {
            "scan": {"scanId": scan_id, "category": "FOOD_BEVERAGE",
                     "normalizedData": assessment["normalizedData"]},
            "product": {"productId": f"PRD-{scan_id}", "name": "QA Test Product",
                        "category": "FOOD_BEVERAGE"},
            "images": images, "declarations": declarations, "assessment": assessment,
            "actor": ACTOR,
        }
        result = save_complete_inspection(payload, files, db_manager=self.db,
                                          uploads_dir=self.uploads)
        self.assertEqual(result["assessment"]["overallStatus"], assessment["overallStatus"])
        self.assertEqual(result["assessment"]["complianceScore"], assessment["complianceScore"])
        self.assertEqual(result["assessment"]["checks"], assessment["checks"])
        self.assertEqual(get_inspection(scan_id, db_manager=self.db), result)
        with self.db.transaction() as conn:
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        return result

    @staticmethod
    def field(value, source=None):
        return {"value": value, "confidence": 0.88, "status": "DETECTED",
                "sourceImageId": source, "sourceImageType": "Front Label",
                "imageRegion": REGION}

    def test_missing_reference_does_not_block_inspection_or_report(self):
        result = self.save("SCAN-QA", {
            "productName": self.field("QA Test Product", "STALE-ID"),
            "brand": self.field("QA Brand", "IMG-FRONT"),
            "mrp": self.field("55", "IMG-BACK"),
            "netQuantity": self.field("200 g", "SCAN-QA__IMG-BACK"),
        })
        d = result["declarations"]
        self.assertEqual(d["productName"]["value"], "QA Test Product")
        self.assertEqual(d["productName"]["confidence"], 0.88)
        self.assertEqual(d["productName"]["status"], "DETECTED")
        self.assertIsNone(d["productName"]["sourceImageId"])
        self.assertIsNone(d["productName"]["imageRegion"])
        for field, img in [("brand", "IMG-FRONT"), ("mrp", "IMG-BACK"),
                           ("netQuantity", "IMG-BACK")]:
            self.assertEqual(d[field]["sourceImageId"], f"SCAN-QA__{img}")
            self.assertEqual(d[field]["imageRegion"], REGION)
        report, denied = create_report_record(
            {"scanId": "SCAN-QA", "assessmentId": "ASM-SCAN-QA"},
            actor=ACTOR, db_manager=self.db,
        )
        self.assertFalse(denied)
        self.assertEqual(report["scanId"], "SCAN-QA")
        self.assertEqual(report["assessmentId"], "ASM-SCAN-QA")

    def test_cross_scan_reference_is_not_linked(self):
        self.save("SCAN-FIRST", {"productName": self.field("QA First", "IMG-FRONT")})
        result = self.save("SCAN-SECOND", {
            "productName": self.field("QA Second", "SCAN-FIRST__IMG-FRONT"),
            "brand": self.field("QA Brand", "IMG-FRONT"),
        })
        self.assertIsNone(result["declarations"]["productName"]["sourceImageId"])
        self.assertIsNone(result["declarations"]["productName"]["imageRegion"])
        self.assertEqual(result["declarations"]["brand"]["sourceImageId"],
                         "SCAN-SECOND__IMG-FRONT")

    def test_scan_without_uploaded_image_can_still_save(self):
        result = self.save("SCAN-NO-IMAGE", {
            "productName": self.field("QA Test Product", "IMG-FRONT"),
            "brand": {"value": "QA Brand", "status": "DETECTED", "confidence": 0.9},
        }, upload=False)
        self.assertIsNone(result["declarations"]["productName"]["sourceImageId"])
        self.assertIsNone(result["declarations"]["brand"]["sourceImageId"])
        self.assertEqual(result["declarations"]["brand"]["value"], "QA Brand")


if __name__ == "__main__":
    unittest.main()
