"""
Unit & API tests for NetQ Check Phase 10D Python Data Normalization & Validation.
"""

from __future__ import annotations

import json
import unittest

from app import app
from auth_service import DEMO_PERSONAS, issue_session_token
from normalization import (
    normalize_consumer_care,
    normalize_date,
    normalize_extracted_data,
    normalize_manufacturer,
    normalize_mrp,
    normalize_quantity,
    normalize_unit_sale_price,
)
from parser import apply_manual_correction, fuse_multi_image_declarations, parse_ocr_declarations


class TestPythonDataNormalization(unittest.TestCase):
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

    def test_unit_conversions_and_invalid_quantities(self):
        self.assertEqual(normalize_quantity("1.5 kg")["normalizedValue"], "1500 g")
        self.assertEqual(normalize_quantity("1.5 kg")["canonicalUnit"], "g")
        self.assertEqual(normalize_quantity("200g")["normalizedValue"], "200 g")
        self.assertEqual(normalize_quantity("1 L")["normalizedValue"], "1000 ml")
        self.assertEqual(normalize_quantity("1 L")["canonicalUnit"], "ml")
        self.assertEqual(normalize_quantity("500 mg")["normalizedValue"], "0.5 g")
        self.assertEqual(normalize_quantity("10 pieces")["normalizedValue"], "10 pcs")
        self.assertEqual(normalize_quantity("10 pieces")["canonicalUnit"], "pcs")

        self.assertFalse(normalize_quantity("0 g")["valid"])
        self.assertFalse(normalize_quantity("-5 kg")["valid"])
        self.assertFalse(normalize_quantity("approx")["valid"])

    def test_currency_normalization_and_rejections(self):
        mrp1 = normalize_mrp("₹120 (Incl. of all taxes)")
        self.assertTrue(mrp1["valid"])
        self.assertEqual(mrp1["normalizedValue"], "120.00 INR")
        self.assertEqual(mrp1["amount"], 120.0)
        self.assertTrue(mrp1["hasTaxClause"])

        mrp2 = normalize_mrp("Rs. 1,250.50/-")
        self.assertTrue(mrp2["valid"])
        self.assertEqual(mrp2["amount"], 1250.5)

        mrp_comma = normalize_mrp("M.R.P. Rs. 32,00")
        self.assertTrue(mrp_comma["valid"])
        self.assertEqual(mrp_comma["amount"], 32.0)

        mrp_single = normalize_mrp("₹4")
        self.assertTrue(mrp_single["valid"])
        self.assertTrue(mrp_single["needsReview"])

        # Reject batch numbers, dates, barcodes, and unit sale prices
        self.assertFalse(normalize_mrp("Batch No 104")["valid"])
        self.assertFalse(normalize_mrp("08/2026")["valid"])
        self.assertFalse(normalize_mrp("Rs. 8901234567890")["valid"])
        self.assertFalse(normalize_mrp("Rs. 28.00 / kg")["valid"])

        usp = normalize_unit_sale_price("Rs. 28.00 / kg")
        self.assertTrue(usp["valid"])
        self.assertEqual(usp["normalizedValue"], "28.00 INR / kg")

    def test_date_parsing_validation_and_no_day_or_expiry_invention(self):
        d1 = normalize_date("15-08-2026")
        self.assertTrue(d1["valid"])
        self.assertEqual(d1["normalizedValue"], "15/08/2026")
        self.assertEqual(d1["precision"], "DAY")

        d2 = normalize_date("08/2026")
        self.assertTrue(d2["valid"])
        self.assertEqual(d2["normalizedValue"], "08/2026")
        self.assertIsNone(d2["day"])
        self.assertEqual(d2["precision"], "MONTH")

        d3 = normalize_date("SEP/26")
        self.assertTrue(d3["valid"])
        self.assertEqual(d3["normalizedValue"], "09/2026")

        d4 = normalize_date("August 2028")
        self.assertTrue(d4["valid"])
        self.assertEqual(d4["normalizedValue"], "08/2028")

        d5 = normalize_date("12 months from packaging")
        self.assertTrue(d5["valid"])
        self.assertEqual(d5["canonicalUnit"], "DURATION")

        # Invalid calendar dates rejected
        self.assertFalse(normalize_date("31/02/2026")["valid"])
        self.assertFalse(normalize_date("13/2026")["valid"])

    def test_manufacturer_and_consumer_care_normalization(self):
        mfg = normalize_manufacturer("  Patanjali Foods Limited , Mumbai  400001 , ")
        self.assertTrue(mfg["valid"])
        self.assertEqual(mfg["normalizedValue"], "Patanjali Foods Limited , Mumbai 400001")
        self.assertEqual(mfg["pinCode"], "400001")

        care = normalize_consumer_care("Toll Free: 1800 108 4488 | Email: CARE@TataConsumer.COM")
        self.assertTrue(care["valid"])
        self.assertEqual(care["phone"], "1800-108-4488")
        self.assertEqual(care["email"], "care@tataconsumer.com")

    def test_full_contract_evidence_manual_correction_and_fusion(self):
        front = parse_ocr_declarations(
            "Tata lodised Salt\nNet Wt: 1.5 kg",
            lines=[
                {"text": "Tata lodised Salt", "bbox": {"x": 5.0, "y": 5.0, "width": 50.0, "height": 8.0}},
                {"text": "Net Wt: 1.5 kg", "bbox": {"x": 5.0, "y": 20.0, "width": 35.0, "height": 5.0}},
            ],
            source_image_id="IMG-F",
            source_image_type="Front Label",
        )
        back = parse_ocr_declarations(
            "M.R.P.: Rs. l20,00\nMfg Date: SEP/26\nConsumer Care: 1800-180-4109",
            lines=[
                {"text": "M.R.P.: Rs. l20,00", "bbox": {"x": 10.0, "y": 30.0, "width": 45.0, "height": 6.0}},
                {"text": "Mfg Date: SEP/26", "bbox": {"x": 10.0, "y": 40.0, "width": 35.0, "height": 5.0}},
                {"text": "Consumer Care: 1800-180-4109", "bbox": {"x": 10.0, "y": 50.0, "width": 60.0, "height": 5.0}},
            ],
            source_image_id="IMG-B",
            source_image_type="Back Label",
        )
        fused = fuse_multi_image_declarations(
            [
                {"sourceImageId": "IMG-F", "sourceImageType": "Front Label", "extractedData": front},
                {"sourceImageId": "IMG-B", "sourceImageType": "Back Label", "extractedData": back},
            ]
        )
        norm = normalize_extracted_data(fused["unifiedData"])

        # Unit conversion + preserved originalValue & bbox
        self.assertEqual(norm["netQuantity"]["normalizedValue"], "1500 g")
        self.assertEqual(norm["netQuantity"]["canonicalUnit"], "g")
        self.assertEqual(norm["netQuantity"]["sourceImageId"], "IMG-F")
        self.assertIsNotNone(norm["netQuantity"]["boundingBox"])

        # Contextual MRP repair + manual verification preserved & confidence NOT inflated
        self.assertEqual(norm["mrp"]["normalizedValue"], "120.00 INR")
        self.assertTrue(norm["mrp"]["manualVerificationRequired"])
        self.assertEqual(norm["mrp"]["confidence"], fused["unifiedData"]["mrp"]["confidence"])

        # Month/Year date normalized; expiryDate NOT inferred from mfgDate
        self.assertEqual(norm["manufactureDate"]["normalizedValue"], "09/2026")
        self.assertIsNone(norm["expiryDate"]["value"])
        self.assertEqual(norm["expiryDate"]["status"], "NOT_DETECTED")

        # Manual correction propagation
        corrected_mrp = apply_manual_correction(fused["unifiedData"]["mrp"], "₹120.00")
        norm_corrected = normalize_extracted_data({**fused["unifiedData"], "mrp": corrected_mrp})
        self.assertTrue(norm_corrected["mrp"]["manualOverride"])
        self.assertFalse(norm_corrected["mrp"]["manualVerificationRequired"])
        self.assertEqual(norm_corrected["mrp"]["originalValue"], fused["unifiedData"]["mrp"]["originalValue"])

    def test_flask_ocr_normalize_endpoint(self):
        resp = self.client.post(
            "/ocr/normalize",
            json={
                "raw_text": "Net Qty: 1 L\nM.R.P.: Rs. 95.00\nMfg Date: 08/2026",
                "source_image_id": "IMG-NORM-1",
                "source_image_type": "Back Label",
            },
            headers=self.auth_headers,
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["normalized"]["netQuantity"]["normalizedValue"], "1000 ml")
        self.assertEqual(payload["normalized"]["mrp"]["normalizedValue"], "95.00 INR")
        self.assertEqual(payload["normalized"]["manufactureDate"]["normalizedValue"], "08/2026")

        bad = self.client.post("/ocr/normalize", json={}, headers=self.auth_headers)
        self.assertEqual(bad.status_code, 400)

    def test_phase3_batch_import_dates_qty_and_multiline_manufacturer(self):
        # 1. Imported electrical commodity: 1 N net quantity must beat title 1.5L; Month & Year of Import; multiline importer + PIN
        imp_text = (
            "VoltEdge Electric Kettle 1.5L\n"
            "Net Quantity: 1 N\n"
            "MRP: Rs. 1499.00 (Incl. of all taxes)\n"
            "Month & Year of Import: 08/2026\n"
            "Country of Origin: Malaysia\n"
            "Imported & Marketed by: VoltEdge India Pvt Ltd,\n\n"
            "MG Road, Bengaluru-560001, Karnataka\n"
            "Customer Care: support@voltedge.example | +918044556677"
        )
        parsed_imp = parse_ocr_declarations(imp_text)
        self.assertEqual(parsed_imp["productName"]["value"], "VoltEdge Electric Kettle 1.5L")
        self.assertEqual(parsed_imp["netQuantity"]["value"], "1 pcs")
        self.assertEqual(parsed_imp["manufactureDate"]["value"], "08/2026")
        self.assertEqual(parsed_imp["countryOfOrigin"]["value"], "Malaysia")
        self.assertIn("Bengaluru-560001", parsed_imp["manufacturer"]["value"] or "")

        # 2. Cosmetics & Beverage: Batch No, Lot No, Pkg. Date, Use Before
        cos_text = (
            "GlowPure Herbal Face Cream\n"
            "Net Volume: 100 ml\n"
            "MRP: Rs. 299.00 (Incl. of all taxes)\n"
            "Batch No: GP-402\n"
            "Pkg. Date: 10/2026\n"
            "Use Before: 09/2028\n"
            "Manufactured by: GlowPure Botanics Pvt Ltd,\n\n"
            "Plot 14, Hadapsar, Pune-411001, Maharashtra"
        )
        parsed_cos = parse_ocr_declarations(cos_text)
        self.assertEqual(parsed_cos["batchNumber"]["value"], "Batch No: GP-402")
        self.assertEqual(parsed_cos["manufactureDate"]["value"], "10/2026")
        self.assertEqual(parsed_cos["expiryDate"]["value"], "09/2028")
        self.assertIn("Pune-411001", parsed_cos["manufacturer"]["value"] or "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
