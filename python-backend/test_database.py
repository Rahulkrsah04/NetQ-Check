"""
Unit & Integration Tests for NetQ Check Python SQLite Database Foundation (Phase 10A).
"""

import tempfile
import unittest
from pathlib import Path

from database import DatabaseManager
from database.repositories import (
    ComplianceRepository,
    DuplicateRecordError,
    ProductRepository,
    RecordNotFoundError,
    RepositoryValidationError,
    ScanRepository,
    UserRepository,
)


class TestSQLiteDatabaseFoundation(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_netq.sqlite3"
        self.db = DatabaseManager(self.db_path)
        self.db.initialize()
        self.users = UserRepository(self.db)
        self.products = ProductRepository(self.db)
        self.scans = ScanRepository(self.db)
        self.compliance = ComplianceRepository(self.db)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_database_initialization_and_table_creation(self):
        self.assertEqual(self.db.get_schema_version(), 1)
        # Idempotent re-initialize
        self.assertEqual(self.db.initialize(), 1)
        tables = set(self.db.list_tables())
        expected = {
            "schema_migrations",
            "users",
            "products",
            "scans",
            "images",
            "declarations",
            "compliance_rules",
            "compliance_assessments",
            "reports",
            "audit_logs",
        }
        self.assertTrue(expected.issubset(tables), f"Missing tables: {expected - tables}")

    def test_crud_operations_across_all_repositories(self):
        user = self.users.create_user(
            {
                "uid": "USR-INSP-01",
                "email": "inspector@netqcheck.gov.in",
                "display_name": "Raj Kumar",
                "role": "INSPECTOR",
                "designation": "Legal Metrology Inspector",
            }
        )
        self.assertEqual(user["role"], "INSPECTOR")
        self.assertTrue(user["created_at"].endswith("Z"))

        updated_user = self.users.update_user_role("USR-INSP-01", "SUPERVISOR")
        self.assertEqual(updated_user["role"], "SUPERVISOR")

        product = self.products.create_product(
            {
                "product_id": "PRD-001",
                "product_name": "Everest Turmeric Powder 200g",
                "category_id": "FOOD_GROCERY",
                "manufacturer": "Everest Food Products Pvt Ltd",
                "brand": "Everest",
                "latest_status": "NEEDS_REVIEW",
                "total_scans": 1,
            }
        )
        self.assertEqual(product["brand"], "Everest")

        updated_product = self.products.update_product("PRD-001", {"latest_status": "COMPLIANT", "total_scans": 2})
        self.assertEqual(updated_product["latest_status"], "COMPLIANT")
        self.assertEqual(len(self.products.search_products(search="Everest", status="COMPLIANT")), 1)

        scan = self.scans.create_scan(
            {
                "scan_id": "SCN-001",
                "product_id": "PRD-001",
                "user_id": "USR-INSP-01",
                "user_name": "Raj Kumar",
                "user_role": "SUPERVISOR",
                "category": "FOOD_GROCERY",
                "status": "NEEDS_REVIEW",
                "raw_ocr_text": "NET WEIGHT 200 g",
                "normalized_data": {"netQuantity": {"value": "200 g", "confidence": 0.96}},
            }
        )
        self.assertEqual(scan["normalized_data"]["netQuantity"]["value"], "200 g")

        img = self.scans.add_scan_image(
            {
                "image_id": "IMG-001",
                "scan_id": "SCN-001",
                "image_type": "Back Label",
                "file_name": "1000346907.webp",
                "file_path": "uploads/SCN-001/1000346907.webp",
                "sha256": "a" * 64,
                "width": 1152,
                "height": 1536,
                "quality_score": 89.0,
                "quality_status": "GOOD",
                "applied_rotation": 90,
            }
        )
        self.assertEqual(img["applied_rotation"], 90)

        decls = self.scans.save_declarations(
            "SCN-001",
            [
                {
                    "declaration_id": "DCL-001",
                    "field_key": "brand",
                    "raw_value": "Lhe",
                    "normalized_value": "Lhe",
                    "original_value": "Lhe",
                    "confidence": 0.75,
                    "status": "NEEDS_REVIEW",
                    "manual_verification_required": True,
                    "source_image_id": "IMG-001",
                    "source_image_type": "Back Label",
                    "image_region": {"x": 10, "y": 20, "width": 30, "height": 12},
                }
            ],
        )
        self.assertEqual(len(decls), 1)
        self.assertTrue(decls[0]["manual_verification_required"])

        rule = self.compliance.upsert_rule(
            {
                "rule_id": "REQ_04",
                "name": "Maximum Retail Price (MRP) Declaration",
                "category": "MRP",
                "requirement_type": "MANDATORY",
                "applicability": "UNIVERSAL",
                "validation_type": "CURRENCY",
                "severity": "HIGH",
                "data_key": "mrp",
            }
        )
        self.assertEqual(rule["rule_id"], "REQ_04")

        asm = self.compliance.save_assessment(
            {
                "assessment_id": "ASM-001",
                "scan_id": "SCN-001",
                "product_id": "PRD-001",
                "user_id": "USR-INSP-01",
                "overall_status": "NEEDS_REVIEW",
                "summary": {"pass": 2, "fail": 0, "review": 1, "total": 3},
                "checks": [{"ruleId": "REQ_04", "status": "NEEDS_REVIEW"}],
            }
        )
        self.assertEqual(asm["overall_status"], "NEEDS_REVIEW")

        rpt = self.compliance.save_report(
            {
                "report_id": "RPT-001",
                "assessment_id": "ASM-001",
                "scan_id": "SCN-001",
                "product_id": "PRD-001",
                "generated_by": "Raj Kumar",
                "generated_by_id": "USR-INSP-01",
                "title": "Inspection Report ASM-001",
                "pdf_path": "reports/ASM-001.pdf",
                "pdf_sha256": "b" * 64,
            }
        )
        self.assertEqual(rpt["report_id"], "RPT-001")

        aud = self.compliance.record_audit_log(
            {
                "audit_id": "AUD-001",
                "user_id": "USR-INSP-01",
                "user_name": "Raj Kumar",
                "user_role": "SUPERVISOR",
                "action": "ASSESSMENT_CREATED",
                "entity_type": "ASSESSMENT",
                "entity_id": "ASM-001",
                "metadata": {"overallStatus": "NEEDS_REVIEW"},
            }
        )
        self.assertEqual(aud["action"], "ASSESSMENT_CREATED")
        self.assertEqual(len(self.compliance.query_audit_logs(action="ASSESSMENT_CREATED")), 1)

    def test_foreign_key_enforcement_and_cascade_behavior(self):
        # Cannot attach image to non-existent scan
        with self.assertRaises(RepositoryValidationError):
            self.scans.add_scan_image(
                {
                    "image_id": "IMG-ORPHAN",
                    "scan_id": "SCN-MISSING",
                    "image_type": "Front Label",
                    "file_path": "uploads/missing.webp",
                    "sha256": "c" * 64,
                }
            )

        # Product referenced by scan cannot be deleted (ON DELETE RESTRICT)
        self.products.create_product(
            {"product_id": "PRD-FK", "product_name": "Jeera 200g", "category_id": "FOOD_GROCERY"}
        )
        self.scans.create_scan({"scan_id": "SCN-FK", "product_id": "PRD-FK", "category": "FOOD_GROCERY"})
        self.scans.add_scan_image(
            {
                "image_id": "IMG-FK",
                "scan_id": "SCN-FK",
                "image_type": "Front Label",
                "file_path": "uploads/jeera.webp",
                "sha256": "d" * 64,
            }
        )
        with self.assertRaises(RepositoryValidationError):
            self.products.delete_product("PRD-FK")

        # Deleting scan cascades to images, then product delete succeeds
        self.assertTrue(self.scans.delete_scan("SCN-FK"))
        self.assertEqual(self.scans.get_images_by_scan("SCN-FK"), [])
        self.assertTrue(self.products.delete_product("PRD-FK"))

    def test_duplicate_identifiers_rejected(self):
        self.products.create_product(
            {"product_id": "PRD-DUP", "product_name": "Item A", "category_id": "FOOD_GROCERY"}
        )
        with self.assertRaises(DuplicateRecordError):
            self.products.create_product(
                {"product_id": "PRD-DUP", "product_name": "Item B", "category_id": "FOOD_GROCERY"}
            )

    def test_transaction_rollback_on_failure(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO products (
                        product_id, product_name, category_id, total_scans, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    ("PRD-ROLLBACK", "Should Rollback", "FOOD_GROCERY", 0, "2026-11-30T00:00:00Z", "2026-11-30T00:00:00Z"),
                )
                raise RuntimeError("Simulated mid-transaction failure")

        self.assertIsNone(self.products.get_product_by_id("PRD-ROLLBACK"))

    def test_invalid_data_handling(self):
        with self.assertRaises(RepositoryValidationError):
            self.users.create_user(
                {"uid": "USR-BAD", "email": "bad@example.com", "display_name": "Bad", "role": "SUPERHERO"}
            )

        with self.assertRaises(RepositoryValidationError):
            self.products.create_product(
                {"product_id": "PRD-NEG", "product_name": "Bad", "category_id": "FOOD_GROCERY", "total_scans": -1}
            )

        self.scans.create_scan({"scan_id": "SCN-IMG-VAL", "category": "FOOD_GROCERY"})
        with self.assertRaises(RepositoryValidationError):
            self.scans.add_scan_image(
                {
                    "image_id": "IMG-DATAURL",
                    "scan_id": "SCN-IMG-VAL",
                    "image_type": "Front Label",
                    "file_path": "data:image/png;base64,AAAA",
                    "sha256": "e" * 64,
                }
            )

        with self.assertRaises(RecordNotFoundError):
            self.products.update_product("PRD-DOES-NOT-EXIST", {"brand": "X"})

    def test_database_reopen_and_persistence(self):
        self.products.create_product(
            {"product_id": "PRD-PERSIST", "product_name": "Nutrela Soya Chunks", "category_id": "FOOD_GROCERY"}
        )
        # Re-open from disk with a brand-new DatabaseManager & repository instance
        reopened_db = DatabaseManager(self.db_path)
        reopened_products = ProductRepository(reopened_db)
        loaded = reopened_products.get_product_by_id("PRD-PERSIST")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["product_name"], "Nutrela Soya Chunks")


if __name__ == "__main__":
    unittest.main(verbosity=2)
