"""
Unit & API tests for NetQ Check Phase 10C Python Declaration Parser.
"""

from __future__ import annotations

import unittest

from app import app
from auth_service import DEMO_PERSONAS, issue_session_token
from parser import (
    apply_manual_correction,
    fuse_multi_image_declarations,
    parse_ocr_declarations,
)


class TestPythonDeclarationParser(unittest.TestCase):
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

    def test_extracts_all_10_fields_with_bbox_and_evidence(self):
        raw_text = (
            "Tata Iodised Salt\n"
            "Net Qty: 1 kg\n"
            "M.R.P.: Rs. 28.00 (Incl. of all taxes)\n"
            "Unit Sale Price: Rs. 28.00 / kg\n"
            "Manufactured by: Tata Consumer Products Ltd., Mumbai 400001\n"
            "Mfg Date: 08/2026\n"
            "Best Before: 07/2028\n"
            "Consumer Care: 1800-108-4488 | care@tataconsumer.com\n"
            "Country of Origin: India\n"
        )
        lines = [
            {"text": "Tata Iodised Salt", "bbox": {"x": 10.0, "y": 5.0, "width": 50.0, "height": 8.0}},
            {"text": "Net Qty: 1 kg", "bbox": {"x": 10.0, "y": 20.0, "width": 30.0, "height": 5.0}},
            {"text": "M.R.P.: Rs. 28.00 (Incl. of all taxes)", "bbox": {"x": 10.0, "y": 30.0, "width": 60.0, "height": 5.0}},
            {"text": "Unit Sale Price: Rs. 28.00 / kg", "bbox": {"x": 10.0, "y": 38.0, "width": 55.0, "height": 5.0}},
            {"text": "Manufactured by: Tata Consumer Products Ltd., Mumbai 400001", "bbox": {"x": 10.0, "y": 46.0, "width": 80.0, "height": 6.0}},
            {"text": "Mfg Date: 08/2026", "bbox": {"x": 10.0, "y": 55.0, "width": 35.0, "height": 5.0}},
            {"text": "Best Before: 07/2028", "bbox": {"x": 10.0, "y": 62.0, "width": 38.0, "height": 5.0}},
            {"text": "Consumer Care: 1800-108-4488 | care@tataconsumer.com", "bbox": {"x": 10.0, "y": 70.0, "width": 75.0, "height": 5.0}},
            {"text": "Country of Origin: India", "bbox": {"x": 10.0, "y": 80.0, "width": 45.0, "height": 5.0}},
        ]
        res = parse_ocr_declarations(raw_text, lines=lines, source_image_id="IMG-10", source_image_type="Back Label")

        self.assertEqual(res["productName"]["value"], "Tata Iodised Salt")
        self.assertEqual(res["brand"]["value"], "Tata")
        self.assertEqual(res["netQuantity"]["value"], "1 kg")
        self.assertEqual(res["mrp"]["value"], "₹28.00")
        self.assertEqual(res["unitSalePrice"]["value"], "Rs. 28.00 / kg")
        self.assertIn("Tata Consumer Products", res["manufacturer"]["value"])
        self.assertEqual(res["manufactureDate"]["value"], "08/2026")
        self.assertEqual(res["expiryDate"]["value"], "07/2028")
        self.assertIn("1800-108-4488", res["consumerCare"]["value"])
        self.assertEqual(res["countryOfOrigin"]["value"], "India")

        self.assertEqual(res["mrp"]["sourceImageId"], "IMG-10")
        self.assertEqual(res["mrp"]["sourceImageType"], "Back Label")
        self.assertIsNotNone(res["mrp"]["boundingBox"])
        self.assertTrue(res["mrp"]["boundingBox"]["isRealCoordinate"])

    def test_ocr_spelling_repairs_and_missing_quantity_not_invented(self):
        raw_text = (
            "Tata lodised Salt\n"
            "M.R.P.: Rs. l20,00\n"
            "Protein 0 g Sodium 38000 mg\n"
            "Sa A2 06:18 L-533\n"
        )
        res = parse_ocr_declarations(raw_text)
        self.assertEqual(res["productName"]["value"], "Tata Iodised Salt")
        self.assertEqual(res["mrp"]["value"], "₹120.00")
        self.assertTrue(res["mrp"]["manualVerificationRequired"])
        self.assertIsNone(res["netQuantity"]["value"])
        self.assertEqual(res["netQuantity"]["status"], "NOT_DETECTED")

    def test_multiple_mrp_values_and_single_digit_flag_manual_review(self):
        multi_mrp = "M.R.P. Rs. 120.00\nMRP Rs. 125.00"
        res_multi = parse_ocr_declarations(multi_mrp)
        self.assertTrue(res_multi["mrp"]["manualVerificationRequired"])
        self.assertEqual(res_multi["mrp"]["status"], "NEEDS_REVIEW")

        single_digit = "M.R.P. ₹4"
        res_single = parse_ocr_declarations(single_digit)
        self.assertEqual(res_single["mrp"]["value"], "₹4")
        self.assertTrue(res_single["mrp"]["manualVerificationRequired"])

    def test_manual_correction_preserves_original_ocr_value(self):
        res = parse_ocr_declarations("M.R.P. ₹4")
        corrected = apply_manual_correction(res["mrp"], "₹45.00", "Verified printed MRP")
        self.assertEqual(corrected["value"], "₹45.00")
        self.assertEqual(corrected["originalValue"], "M.R.P. ₹4")
        self.assertTrue(corrected["manualOverride"])
        self.assertFalse(corrected["manualVerificationRequired"])

    def test_front_back_fusion_equivalence_and_conflict_detection(self):
        front = parse_ocr_declarations(
            "Everest Turmeric Powder\nNet Wt: 1 kg\nMRP: Rs. 120.00",
            source_image_id="IMG-F",
            source_image_type="Front Label",
        )
        back_same = parse_ocr_declarations(
            "Net Qty: 1000 g\nM.R.P.: ₹120\nPacked by: Everest Food Products Pvt. Ltd.",
            source_image_id="IMG-B",
            source_image_type="Back Label",
        )
        fused_ok = fuse_multi_image_declarations(
            [
                {"sourceImageId": "IMG-F", "sourceImageType": "Front Label", "extractedData": front},
                {"sourceImageId": "IMG-B", "sourceImageType": "Back Label", "extractedData": back_same},
            ]
        )
        self.assertFalse(fused_ok["hasConflicts"])
        self.assertIn(fused_ok["unifiedData"]["netQuantity"]["value"], ("1 kg", "1000 g"))
        self.assertIn("Everest", fused_ok["unifiedData"]["manufacturer"]["value"])

        back_conflict = parse_ocr_declarations(
            "M.R.P.: ₹135.00",
            source_image_id="IMG-B2",
            source_image_type="Back Label",
        )
        fused_conflict = fuse_multi_image_declarations(
            [
                {"sourceImageId": "IMG-F", "sourceImageType": "Front Label", "extractedData": front},
                {"sourceImageId": "IMG-B2", "sourceImageType": "Back Label", "extractedData": back_conflict},
            ]
        )
        self.assertTrue(fused_conflict["hasConflicts"])
        self.assertEqual(fused_conflict["conflicts"][0]["field"], "mrp")
        self.assertTrue(fused_conflict["unifiedData"]["mrp"]["manualVerificationRequired"])

    def test_two_column_dotmatrix_promo_weight_usp_mrp_and_dates(self):
        raw_text = (
            "Nutrela Soya\n"
            "Manufactured & Marketed By :\n"
            "Patanjali Foods Limited, 616, Tulsiani Chambers\n"
            "Nariman Point, Mumbai-400021, Maharashtra\n"
            "18001804109 wecare@patanjalifoods.co.in\n"
            "Co 25 Le SOYACHUNES\n"
            "Net Qty:\n"
            "Pkg. Date:\n"
            "Use by Date:\n"
            "MRP; USP:\n"
            "225 g(200g+25g)*\n"
            "TC26H04A\n"
            "25-08-26\n"
            "24-08-27\n"
            "Rs. 55. 00(Rs.0.28/g)\n"
        )
        res = parse_ocr_declarations(raw_text, source_image_id="IMG-DOT", source_image_type="Back Label")
        self.assertEqual(res["productName"]["value"], "Nutrela Soya")
        self.assertEqual(res["brand"]["value"], "Nutrela")
        self.assertEqual(res["netQuantity"]["value"], "225 g")
        self.assertEqual(res["mrp"]["value"], "₹55.00")
        self.assertEqual(res["unitSalePrice"]["value"], "Rs.0.28/g")
        self.assertIn("400021", res["manufacturer"]["value"])
        self.assertEqual(res["manufactureDate"]["value"], "25-08-26")
        self.assertEqual(res["expiryDate"]["value"], "24-08-27")
        self.assertEqual(res["consumerCare"]["value"], "18001804109 | wecare@patanjalifoods.co.in")

    def test_flask_ocr_parse_endpoint(self):
        resp = self.client.post(
            "/ocr/parse",
            json={
                "raw_text": "Net Qty: 200 g\nM.R.P.: Rs. 95.00",
                "source_image_id": "IMG-API",
                "source_image_type": "Back Label",
            },
            headers=self.auth_headers,
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["declarations"]["netQuantity"]["value"], "200 g")
        self.assertEqual(data["declarations"]["mrp"]["value"], "₹95.00")

        bad = self.client.post("/ocr/parse", json={}, headers=self.auth_headers)
        self.assertEqual(bad.status_code, 400)

    def test_identity_evidence_rejects_non_product_text(self):
        raw = "giotelN kote in dal, egg, wheat, milk\n1, at, 12%, Patanjali Foods Limited"
        result = parse_ocr_declarations(raw, source_image_type="Back Label")
        self.assertIsNone(result["productName"]["value"])
        self.assertIsNone(result["brand"]["value"])
        self.assertEqual(result["manufacturer"]["value"], "Patanjali Foods Limited")
        self.assertTrue(result["manufacturer"]["manualVerificationRequired"])
        result = parse_ocr_declarations("NUTRELA\nSOYAIGHUNKS\nAlso available\nMini Chunks")
        self.assertEqual(result["productName"]["value"], "NUTRELA SOYA Chunks")
        self.assertTrue(result["productName"]["manualVerificationRequired"])
        result = parse_ocr_declarations("Brand: VoltEdge\nProduct Name: Electric Kettle 1.5L", source_image_type="Back Label")
        self.assertEqual(result["brand"]["value"], "VoltEdge")
        self.assertEqual(result["productName"]["value"], "Electric Kettle 1.5L")
        result = parse_ocr_declarations("Tata Iodised Salt", lines=[{"text": "Tata Iodised Salt", "confidence": .42}])
        self.assertLessEqual(result["productName"]["confidence"], .42)
        self.assertTrue(result["productName"]["manualVerificationRequired"])

    def test_front_title_with_pack_size_retains_review_and_evidence(self):
        raw = "JEERA - 200g"
        result = parse_ocr_declarations(raw, lines=[{"text": raw, "confidence": .91, "bbox": {"x": 8, "y": 12, "width": 57, "height": 7}}])
        self.assertEqual(result["productName"]["value"], "JEERA")
        self.assertEqual(result["productName"]["originalValue"], raw)
        self.assertTrue(result["productName"]["manualVerificationRequired"])
        self.assertIsNotNone(result["productName"]["boundingBox"])
        self.assertIsNone(parse_ocr_declarations("Ingredients: JEERA - 200g")["productName"]["value"])
        self.assertIsNone(parse_ocr_declarations("JEERA - 200g", source_image_type="Back Label")["productName"]["value"])

    def test_secondary_price_and_front_identity_priority(self):
        from parser.field_extractors import extract_mrp
        raw = "MRP; USP: oe\npi oe Gacrs. 0. 28-8)\nRs 55. 00(Rs. 0.289)"
        self.assertEqual(extract_mrp(raw)["packageMRP"], "₹55.00")
        front = parse_ocr_declarations("Nutrela\nSOYAIGHUNKS", source_image_type="Front Label")
        back = parse_ocr_declarations("Nutrela Granules", source_image_type="Back Label")
        front["productName"]["confidence"] = .58
        back["productName"]["confidence"] = .72
        fused = fuse_multi_image_declarations([front, back])
        self.assertEqual(fused["unifiedData"]["productName"]["value"], "Nutrela SOYA Chunks")
        self.assertTrue(fused["unifiedData"]["productName"]["manualVerificationRequired"])

    def test_malformed_numeric_ocr_punctuation_never_throws_500(self):
        malformed_samples = [
            "M.R.P.: Rs. ,\nNet Qty: .. g\nRs. ,55",
            "MRP Rs. ,50\n1.2.3 g\nNet Qty: 1..2 kg",
            "MRP ₹,\nNet Quantity: .. ml",
        ]
        for idx, txt in enumerate(malformed_samples):
            resp = self.client.post(
                "/ocr/parse",
                json={"raw_text": txt, "source_image_id": f"IMG-MAL-{idx}"},
                headers=self.auth_headers,
            )
            self.assertEqual(resp.status_code, 200)
            payload = resp.get_json()
            self.assertTrue(payload["success"])

        fused = fuse_multi_image_declarations(
            [
                {
                    "sourceImageId": "IMG-A",
                    "sourceImageType": "Back Label",
                    "extractedData": {
                        "mrp": {"value": "Rs. ,", "confidence": 0.6},
                        "netQuantity": {"value": ".. g", "confidence": 0.6},
                    },
                },
                {
                    "sourceImageId": "IMG-B",
                    "sourceImageType": "Front Label",
                    "extractedData": {
                        "mrp": {"value": "Rs. 55.00", "confidence": 0.9},
                        "netQuantity": {"value": "200 g", "confidence": 0.9},
                    },
                },
            ]
        )
        self.assertEqual(fused["unifiedData"]["mrp"]["value"], "Rs. 55.00")
        self.assertEqual(fused["unifiedData"]["netQuantity"]["value"], "200 g")

        bad_items = self.client.post(
            "/ocr/parse",
            json={"images": ["not-a-dict"]},
            headers=self.auth_headers,
        )
        self.assertEqual(bad_items.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
