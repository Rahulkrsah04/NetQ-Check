"""Dependency-light regression tests for unsafe numeric normalization and date review."""
import unittest

from normalization import normalize_mrp, normalize_unit_sale_price, normalize_extracted_data
from compliance import evaluate_compliance


class StabilityValidationTests(unittest.TestCase):
    def test_negative_and_truncated_prices_are_not_positive_prices(self):
        for value in ("₹-55", "₹−55", "-₹55", "₹55.123", "₹1,234,5"):
            with self.subTest(value=value):
                self.assertFalse(normalize_mrp(value)["valid"])
        for value in ("₹-0.28/g", "₹0.281/g"):
            self.assertFalse(normalize_unit_sale_price(value)["valid"])
        self.assertEqual(normalize_mrp("Rs. 1,250.50/-")["amount"], 1250.5)
        self.assertEqual(normalize_mrp("₹55")["amount"], 55)
        self.assertEqual(normalize_mrp("Rs. 32,00")["amount"], 32)
        self.assertEqual(normalize_unit_sale_price("Rs. 0.28/g")["amount"], 0.28)

    def test_invalid_amount_and_quantity_cannot_pass_compliance(self):
        data = {
            "mrp": {"value": "₹-55 (inclusive of all taxes)", "confidence": .95, "manualOverride": True},
            "netQuantity": {"value": "-5 kg", "confidence": .95, "manualOverride": True},
        }
        checks = {item["dataKey"]: item for item in evaluate_compliance(data, "FOOD_GROCERY")["assessments"]}
        self.assertEqual(checks["mrp"]["status"], "FAIL")
        self.assertEqual(checks["netQuantity"]["status"], "FAIL")

    def test_expiry_before_manufacture_reviews_without_inventing_day(self):
        def normalize(mfg, expiry):
            return normalize_extracted_data({
                "manufactureDate": {"value": mfg, "confidence": .9},
                "expiryDate": {"value": expiry, "confidence": .9},
            })["expiryDate"]
        self.assertTrue(normalize("25-08-26", "24-08-26")["manualVerificationRequired"])
        self.assertTrue(normalize("09/2026", "08/2026")["manualVerificationRequired"])
        self.assertFalse(normalize("25-08-26", "08/2026")["manualVerificationRequired"])
        self.assertFalse(normalize("25-08-26", "24-08-27")["manualVerificationRequired"])
        self.assertFalse(normalize("25-08-26", "12 months from packaging")["manualVerificationRequired"])
        self.assertFalse(normalize("25-08-26", "31/02/2027")["parsedDetails"]["valid"])
