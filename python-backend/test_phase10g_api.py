"""
Phase 10G Backend Integration Tests:
- /compliance/evaluate + /api/inspections atomic SQLite persistence
- Multipart on-disk image upload + /api/images/<image_id> retrieval
- Duplicate scan_id protection (409 Conflict)
- Transaction rollback + disk file cleanup on failure
- Explicit localStorage migration (idempotent, excludes auth secrets)
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ["NETQ_DB_PATH"] = str(Path(tempfile.mkdtemp(prefix="netq_10g_db_")) / "test_10g.db")
os.environ["NETQ_UPLOADS_DIR"] = str(Path(tempfile.mkdtemp(prefix="netq_10g_uploads_")))

import app as flask_app_module
from auth_service import DEMO_PERSONAS, ensure_seed_users, issue_session_token
from database.db import DatabaseManager


PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00"
    b"\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


class Phase10GBackendApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        db = DatabaseManager(os.environ["NETQ_DB_PATH"])
        db.initialize()
        ensure_seed_users(db)
        cls.client = flask_app_module.app.test_client()
        token = issue_session_token(
            {
                "uid": DEMO_PERSONAS["SUPERVISOR"]["uid"],
                "email": DEMO_PERSONAS["SUPERVISOR"]["email"],
                "displayName": DEMO_PERSONAS["SUPERVISOR"]["displayName"],
                "role": "SUPERVISOR",
            }
        )
        cls.auth_headers = {"Authorization": f"Bearer {token}"}

    def test_01_evaluate_and_persist_multipart_inspection(self) -> None:
        declarations = {
            "productName": {
                "value": "Nutrela Soya Chunks",
                "rawValue": "Nutrels Soye",
                "originalValue": "Nutrels Soye",
                "normalizedValue": "Nutrela Soya Chunks",
                "confidence": 0.99,
                "status": "MANUALLY_VERIFIED",
                "isManualEdit": True,
                "manualVerificationRequired": False,
                "rejectedAsNoise": False,
                "sourceImageId": "IMG-01",
                "sourceImageType": "Front Label",
                "imageRegion": {"x": 10, "y": 20, "width": 120, "height": 30},
            },
            "netQuantity": {
                "value": "200 g",
                "rawValue": "200g",
                "originalValue": "200g",
                "normalizedValue": "200 g",
                "confidence": 0.92,
                "status": "DETECTED",
                "isManualEdit": False,
                "manualVerificationRequired": False,
                "rejectedAsNoise": False,
                "sourceImageId": "IMG-01",
                "sourceImageType": "Front Label",
            },
            "mrp": {
                "value": "Rs. 55.00",
                "rawValue": "MRP Rs 55.00",
                "originalValue": "MRP Rs 55.00",
                "normalizedValue": "55.00",
                "confidence": 0.88,
                "status": "DETECTED",
                "sourceImageId": "IMG-01",
                "sourceImageType": "Front Label",
            },
        }

        eval_resp = self.client.post(
            "/compliance/evaluate",
            json={"declarations": declarations, "productCategory": "FOOD_BEVERAGE"},
            headers=self.auth_headers,
        )
        self.assertEqual(eval_resp.status_code, 200)
        assessment = eval_resp.get_json()
        self.assertIn("overallStatus", assessment)
        self.assertIn("complianceScore", assessment)

        metadata = {
            "scan": {
                "scanId": "SCAN-10G-001",
                "category": "FOOD_BEVERAGE",
                "scannedBy": "Priya Nair",
                "scannedById": "USR-INSP-01",
            },
            "product": {
                "productId": "PRD-10G-001",
                "name": "Nutrela Soya Chunks",
                "brand": "Nutrela",
                "category": "FOOD_BEVERAGE",
            },
            "images": [
                {
                    "imageId": "IMG-01",
                    "imageType": "Front Label",
                    "fileName": "front.png",
                    "width": 450,
                    "height": 600,
                    "qualityScore": 0.84,
                    "qualityStatus": "GOOD",
                    "appliedRotation": 0,
                }
            ],
            "declarations": declarations,
            "assessment": assessment,
            "actor": {
                "userId": "USR-INSP-01",
                "userName": "Priya Nair",
                "userRole": "INSPECTOR",
            },
        }

        save_resp = self.client.post(
            "/api/inspections",
            data={
                "metadata": json.dumps(metadata),
                "image_IMG-01": (io.BytesIO(PNG_1X1), "front.png", "image/png"),
            },
            headers=self.auth_headers,
            content_type="multipart/form-data",
        )
        self.assertEqual(save_resp.status_code, 201, save_resp.get_json())
        saved = save_resp.get_json()
        self.assertTrue(saved["success"])
        self.assertEqual(saved["scan"]["scanId"], "SCAN-10G-001")
        self.assertEqual(len(saved["images"]), 1)
        image_url = saved["images"][0]["url"]
        self.assertTrue(image_url.startswith("/api/images/"))

        # Fetch image bytes back from /api/images/<image_id>
        img_resp = self.client.get(image_url, headers=self.auth_headers)
        self.assertEqual(img_resp.status_code, 200)
        self.assertEqual(img_resp.data, PNG_1X1)
        img_resp.close()

        # Verify list endpoint
        list_resp = self.client.get("/api/inspections", headers=self.auth_headers)
        self.assertEqual(list_resp.status_code, 200)
        items = list_resp.get_json()["inspections"]
        self.assertTrue(any(it["scanId"] == "SCAN-10G-001" for it in items))

        # Verify detail endpoint restores manual edit & originalValue
        asm_id = saved["assessment"]["assessmentId"]
        detail_resp = self.client.get(f"/api/inspections/{asm_id}", headers=self.auth_headers)
        self.assertEqual(detail_resp.status_code, 200)
        detail = detail_resp.get_json()
        self.assertTrue(detail["declarations"]["productName"]["isManualEdit"])
        self.assertEqual(detail["declarations"]["productName"]["originalValue"], "Nutrels Soye")
        self.assertEqual(detail["declarations"]["productName"]["normalizedValue"], "Nutrela Soya Chunks")

    def test_02_duplicate_scan_rejected(self) -> None:
        dup_resp = self.client.post(
            "/api/inspections",
            json={
                "scan": {"scanId": "SCAN-10G-001", "category": "GENERAL_PACKAGED"},
                "declarations": {},
                "assessment": {"overallStatus": "NON_COMPLIANT", "complianceScore": 0},
            },
            headers=self.auth_headers,
        )
        self.assertEqual(dup_resp.status_code, 409)
        body = dup_resp.get_json()
        self.assertEqual(body["code"], "DUPLICATE_INSPECTION")

    def test_03_transaction_rollback_cleans_written_files(self) -> None:
        bad_metadata = {
            "scan": {"scanId": "SCAN-10G-FAIL", "category": "GENERAL_PACKAGED"},
            "images": [{"imageId": "IMG-FAIL", "imageType": "Front Label", "fileName": "fail.png"}],
            "declarations": {},
            # Missing overallStatus triggers validation failure inside transaction
            "assessment": {"complianceScore": 50},
        }
        resp = self.client.post(
            "/api/inspections",
            data={
                "metadata": json.dumps(bad_metadata),
                "image_IMG-FAIL": (io.BytesIO(PNG_1X1), "fail.png", "image/png"),
            },
            headers=self.auth_headers,
            content_type="multipart/form-data",
        )
        self.assertGreaterEqual(resp.status_code, 400)
        # Ensure scan was NOT saved and uploaded directory for SCAN-10G-FAIL does not exist
        detail_resp = self.client.get("/api/inspections/SCAN-10G-FAIL", headers=self.auth_headers)
        self.assertEqual(detail_resp.status_code, 404)
        fail_dir = Path(os.environ["NETQ_UPLOADS_DIR"]) / "SCAN-10G-FAIL"
        self.assertFalse(fail_dir.exists())

    def test_04_localstorage_migration_idempotent(self) -> None:
        legacy_payload = {
            "products": [{"productId": "PRD-LEG-1", "name": "Legacy Tea", "brand": "Assam", "category": "FOOD_BEVERAGE"}],
            "scans": [
                {
                    "scanId": "SCAN-LEG-1",
                    "productId": "PRD-LEG-1",
                    "category": "FOOD_BEVERAGE",
                    "scannedBy": "Demo Inspector",
                    "extractedData": {"productName": {"value": "Legacy Tea", "confidence": 0.9, "status": "DETECTED"}},
                }
            ],
            "assessments": [
                {
                    "assessmentId": "ASM-LEG-1",
                    "scanId": "SCAN-LEG-1",
                    "overallStatus": "REVIEW_REQUIRED",
                    "complianceScore": 65.0,
                    "checks": [],
                    "issues": [],
                    "reviewItems": [],
                }
            ],
            # Auth secrets must be ignored
            "users": [{"username": "admin", "password": "secret"}],
        }
        first = self.client.post("/api/migration/localstorage", json=legacy_payload, headers=self.auth_headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.get_json()["migratedScans"], 1)

        second = self.client.post("/api/migration/localstorage", json=legacy_payload, headers=self.auth_headers)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.get_json()["migratedScans"], 0)
        self.assertEqual(second.get_json()["skippedScans"], 1)

    def test_05_dashboard_products_reports_and_audit_logs_reflect_saved_inspection(self) -> None:
        # Dashboard, products, reports, and audit logs reflect SCAN-10G-001 persisted in test_01
        dash = self.client.get("/api/dashboard", headers=self.auth_headers)
        self.assertEqual(dash.status_code, 200)
        d_json = dash.get_json()
        self.assertTrue(d_json["success"])
        self.assertGreaterEqual(d_json["metrics"]["totalInspections"], 1)
        self.assertTrue(any(it["scanId"] == "SCAN-10G-001" for it in d_json["recentInspections"]))

        prods = self.client.get("/api/products?search=Nutrela", headers=self.auth_headers)
        self.assertEqual(prods.status_code, 200)
        p_items = prods.get_json()["products"]
        self.assertTrue(any(p["productId"] == "PRD-10G-001" for p in p_items))
        nutrela = next(p for p in p_items if p["productId"] == "PRD-10G-001")
        self.assertTrue(str(nutrela.get("image") or "").startswith("/api/images/"))

        p_detail = self.client.get("/api/products/PRD-10G-001", headers=self.auth_headers)
        self.assertEqual(p_detail.status_code, 200)
        self.assertEqual(p_detail.get_json()["product"]["productId"], "PRD-10G-001")
        self.assertGreaterEqual(len(p_detail.get_json()["scans"]), 1)

        rep_post = self.client.post(
            "/api/reports",
            json={"scanId": "SCAN-10G-001", "productId": "PRD-10G-001", "title": "Phase 2 Test Report"},
            headers=self.auth_headers,
        )
        self.assertEqual(rep_post.status_code, 201)
        self.assertTrue(rep_post.get_json()["report"]["reportId"].startswith("RPT-"))

        rep_list = self.client.get("/api/reports", headers=self.auth_headers)
        self.assertEqual(rep_list.status_code, 200)
        r_json = rep_list.get_json()
        self.assertGreaterEqual(r_json["generatedCount"], 1)
        self.assertTrue(any(it["scanId"] == "SCAN-10G-001" for it in r_json["inspections"]))

        aud = self.client.get("/api/audit-logs?action=REPORT_GENERATED", headers=self.auth_headers)
        self.assertEqual(aud.status_code, 200)
        self.assertGreaterEqual(len(aud.get_json()["logs"]), 1)

    def test_06_manual_correction_patch_updates_declarations_compliance_and_audit(self) -> None:
        patch_resp = self.client.patch(
            "/api/inspections/SCAN-10G-001/declarations",
            json={
                "category": "FOOD_GROCERY",
                "declarations": {
                    "netQuantity": {"value": "250 g"},
                    "mrp": {"value": "Rs. 60.00 (incl. of all taxes)"},
                    "manufacturer": {"value": "Patanjali Foods Ltd, Mumbai - 400021, Maharashtra"},
                    "manufactureDate": {"value": "01/08/2026"},
                    "expiryDate": {"value": "01/08/2027"},
                    "consumerCare": {"value": "18001804109 | wecare@patanjalifoods.co.in"},
                },
            },
            headers=self.auth_headers,
        )
        self.assertEqual(patch_resp.status_code, 200, patch_resp.get_json())
        updated = patch_resp.get_json()
        self.assertEqual(updated["declarations"]["netQuantity"]["value"], "250 g")
        self.assertEqual(updated["declarations"]["netQuantity"]["normalizedValue"], "250 g")
        self.assertTrue(updated["declarations"]["netQuantity"]["isManualEdit"])
        self.assertEqual(updated["declarations"]["productName"]["originalValue"], "Nutrels Soye")

        # Verify persisted reload & DATA_EDITED audit trail
        reloaded = self.client.get("/api/inspections/SCAN-10G-001", headers=self.auth_headers)
        self.assertEqual(reloaded.status_code, 200)
        self.assertEqual(reloaded.get_json()["declarations"]["netQuantity"]["value"], "250 g")
        aud = self.client.get("/api/audit-logs?action=DATA_EDITED", headers=self.auth_headers)
        self.assertEqual(aud.status_code, 200)
        self.assertTrue(any(log["entityId"] == "SCAN-10G-001" for log in aud.get_json()["logs"]))

    def test_07_inspector_ownership_isolation_and_rbac(self) -> None:
        reg_a = self.client.post(
            "/api/auth/register",
            json={"email": "owner.a@example.test", "password": "Password!123", "name": "Inspector Alpha"},
        )
        self.assertEqual(reg_a.status_code, 201)
        tok_a = reg_a.get_json()["token"]
        hdr_a = {"Authorization": f"Bearer {tok_a}"}

        reg_b = self.client.post(
            "/api/auth/register",
            json={"email": "owner.b@example.test", "password": "Password!123", "name": "Inspector Beta"},
        )
        self.assertEqual(reg_b.status_code, 201)
        tok_b = reg_b.get_json()["token"]
        hdr_b = {"Authorization": f"Bearer {tok_b}"}

        decls = {"productName": {"value": "Alpha Oats", "confidence": 0.9, "status": "DETECTED"}}
        ev = self.client.post(
            "/compliance/evaluate",
            json={"declarations": decls, "productCategory": "FOOD_GROCERY"},
            headers=hdr_a,
        ).get_json()
        save_a = self.client.post(
            "/api/inspections",
            data={
                "metadata": json.dumps(
                    {
                        "scan": {"scanId": "SCAN-OWN-A1", "category": "FOOD_GROCERY"},
                        "product": {"productId": "PRD-OWN-A1", "name": "Alpha Oats", "category": "FOOD_GROCERY"},
                        "images": [{"imageId": "IMG-A1", "imageType": "Front Label", "fileName": "a1.png"}],
                        "declarations": decls,
                        "assessment": ev,
                    }
                ),
                "image_IMG-A1": (io.BytesIO(PNG_1X1), "a1.png", "image/png"),
            },
            headers=hdr_a,
            content_type="multipart/form-data",
        )
        self.assertEqual(save_a.status_code, 201)
        img_url = save_a.get_json()["images"][0]["url"]

        # Inspector B must not see Inspector A's scan, detail, image, product, edit, or report
        self.assertFalse(
            any(s["scanId"] == "SCAN-OWN-A1" for s in self.client.get("/api/inspections", headers=hdr_b).get_json()["inspections"])
        )
        self.assertEqual(self.client.get("/api/inspections/SCAN-OWN-A1", headers=hdr_b).status_code, 403)
        self.assertEqual(self.client.get(img_url, headers=hdr_b).status_code, 403)
        self.assertEqual(self.client.get("/api/products/PRD-OWN-A1", headers=hdr_b).status_code, 403)
        self.assertEqual(
            self.client.patch(
                "/api/inspections/SCAN-OWN-A1/declarations",
                json={"declarations": {"netQuantity": {"value": "100 g"}}},
                headers=hdr_b,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/api/reports", json={"scanId": "SCAN-OWN-A1"}, headers=hdr_b).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/audit-logs", headers=hdr_b).status_code, 403)

        # Supervisor CAN inspect cross-user records cleanly
        self.assertEqual(self.client.get("/api/inspections/SCAN-OWN-A1", headers=self.auth_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/products/PRD-OWN-A1", headers=self.auth_headers).status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
