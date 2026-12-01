"""
Unit & Flask API tests for NetQ Check Phase 10F Python Compliance Engine.
"""

from __future__ import annotations

import unittest

from app import app
from auth_service import DEMO_PERSONAS, issue_session_token
from compliance import RULE_SET_VERSION, evaluate_compliance


def make_compliant_food_declarations():
    return {
        "manufacturer": {
            "value": "Patanjali Foods Limited, Mumbai 400001",
            "confidence": 0.92,
            "sourceImageId": "IMG-B",
            "sourceImageType": "Back Label",
        },
        "productName": {
            "value": "Nutrela Soya Chunks",
            "confidence": 0.90,
            "sourceImageId": "IMG-F",
            "sourceImageType": "Front Label",
        },
        "netQuantity": {
            "value": "200 g",
            "confidence": 0.95,
            "sourceImageId": "IMG-B",
            "sourceImageType": "Back Label",
        },
        "mrp": {
            "value": "₹55.00 (Inclusive of all taxes)",
            "confidence": 0.95,
            "sourceImageId": "IMG-B",
            "sourceImageType": "Back Label",
        },
        "manufactureDate": {
            "value": "08/2026",
            "confidence": 0.92,
            "sourceImageId": "IMG-B",
            "sourceImageType": "Back Label",
        },
        "consumerCare": {
            "value": "1800-180-4109 | care@patanjali.com",
            "confidence": 0.90,
            "sourceImageId": "IMG-B",
            "sourceImageType": "Back Label",
        },
        "batchNumber": {
            "value": "Batch No: B-204",
            "confidence": 0.90,
            "sourceImageId": "IMG-B",
            "sourceImageType": "Back Label",
        },
    }


class TestPythonComplianceEngine(unittest.TestCase):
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

    def test_all_10_rules_and_summary_counts(self):
        res = evaluate_compliance(make_compliant_food_declarations(), "FOOD_GROCERY")
        self.assertEqual(res["ruleSetVersion"], RULE_SET_VERSION)
        self.assertEqual(res["summary"]["total"], 10)
        by_id = {a["ruleId"]: a for a in res["assessments"]}

        for rid in ("REQ_01", "REQ_02", "REQ_03", "REQ_04", "REQ_05", "REQ_06", "REQ_09"):
            self.assertEqual(by_id[rid]["status"], "PASS", f"Expected {rid} PASS")
        # Domestic food -> REQ_07 & REQ_08 (200 g <= 1 kg) NOT_APPLICABLE
        self.assertEqual(by_id["REQ_07"]["status"], "NOT_APPLICABLE")
        self.assertEqual(by_id["REQ_08"]["status"], "NOT_APPLICABLE")
        # Font height inspection -> always REVIEW (informational, LOW severity)
        self.assertEqual(by_id["REQ_10"]["status"], "REVIEW")
        self.assertEqual(res["overallStatus"], "COMPLIANT")
        self.assertEqual(res["passedCount"], 7)
        self.assertEqual(res["failedCount"], 0)
        self.assertEqual(res["notApplicableCount"], 2)
        self.assertEqual(res["reviewCount"], 1)
        self.assertAlmostEqual(res["complianceScore"], 87.5, places=2)

    def test_imported_and_large_quantity_applicability(self):
        decls = make_compliant_food_declarations()
        decls["netQuantity"] = {"value": "1.5 kg", "confidence": 0.95}
        res_large = evaluate_compliance(decls, "IMPORTED")
        by_id = {a["ruleId"]: a for a in res_large["assessments"]}
        # IMPORTED requires REQ_07 (missing -> FAIL), skips REQ_09 (NOT_APPLICABLE), >1 kg triggers REQ_08 (missing -> FAIL)
        self.assertEqual(by_id["REQ_07"]["status"], "FAIL")
        self.assertEqual(by_id["REQ_08"]["status"], "FAIL")
        self.assertEqual(by_id["REQ_09"]["status"], "NOT_APPLICABLE")
        self.assertEqual(res_large["overallStatus"], "NON_COMPLIANT")

    def test_missing_mandatory_declaration_is_fail_not_pass(self):
        decls = make_compliant_food_declarations()
        decls["mrp"] = {"value": None, "confidence": 0.0, "status": "NOT_DETECTED"}
        res = evaluate_compliance(decls, "FOOD_GROCERY")
        by_id = {a["ruleId"]: a for a in res["assessments"]}
        self.assertEqual(by_id["REQ_04"]["status"], "FAIL")
        self.assertEqual(res["overallStatus"], "NON_COMPLIANT")

    def test_manual_review_and_rejected_noise_safety(self):
        decls = make_compliant_food_declarations()
        decls["productName"] = {
            "value": "Nutrela Soya",
            "confidence": 0.85,
            "manualVerificationRequired": True,
        }
        res = evaluate_compliance(decls, "FOOD_GROCERY")
        by_id = {a["ruleId"]: a for a in res["assessments"]}
        self.assertEqual(by_id["REQ_02"]["status"], "REVIEW")
        self.assertTrue(by_id["REQ_02"]["manualVerificationRequired"])
        self.assertEqual(res["overallStatus"], "NEEDS_REVIEW")

        decls["productName"] = {
            "value": None,
            "originalValue": "» == ||",
            "confidence": 0.0,
            "rejectedAsNoise": True,
            "rejectionReason": "symbol_or_artifact_dominated",
        }
        res_noise = evaluate_compliance(decls, "FOOD_GROCERY")
        by_id_noise = {a["ruleId"]: a for a in res_noise["assessments"]}
        self.assertEqual(by_id_noise["REQ_02"]["status"], "FAIL")
        self.assertTrue(by_id_noise["REQ_02"]["rejectedAsNoise"])
        self.assertEqual(res_noise["overallStatus"], "NON_COMPLIANT")

    def test_flask_compliance_evaluate_endpoint(self):
        resp = self.client.post(
            "/compliance/evaluate",
            json={
                "declarations": make_compliant_food_declarations(),
                "productCategory": "FOOD_GROCERY",
            },
            headers=self.auth_headers,
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["overallStatus"], "COMPLIANT")
        self.assertEqual(data["ruleSetVersion"], RULE_SET_VERSION)
        self.assertEqual(len(data["assessments"]), 10)

        bad = self.client.post("/compliance/evaluate", json={}, headers=self.auth_headers)
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
