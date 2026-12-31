"""Field-specific confidence regressions: do not reward neighbouring OCR noise."""
import unittest

from compliance.assessment_engine import evaluate_compliance
from normalization import normalize_extracted_data
from parser import parse_ocr_declarations
from parser.value_evidence import exact_value_support


def reading(text, scores):
    tokens = text.split()
    assert len(tokens) == len(scores)
    return {"text": text, "confidence": sum(scores) / len(scores),
            "wordEvidence": [{"text": t, "confidence": c} for t, c in zip(tokens, scores)],
            "bbox": {"x": 10, "y": 10, "width": 80, "height": 5}}


class ValueConfidenceTests(unittest.TestCase):
    def test_correct_nutrela_declaration_tokens_ignore_unrelated_noise(self):
        rows = [
            reading("Product Name: Nutrela Soya Chunks", [.2, .2, .9, .91, .9]),
            reading("Net Qty: 225 g artifact", [.2, .2, .94, .91, .1]),
            reading("M.R.P. Rs. 55.00 artifact", [.3, .9, .93, .1]),
            reading("Manufactured by: Patanjali Foods Limited, Mumbai", [.2, .2, .94, .93, .91, .9]),
            reading("Mfg Date: 25-08-26", [.2, .2, .87]),
            reading("Expiry Date: 24-08-27", [.2, .2, .89]),
            reading("Consumer Care: 18001804109 artifact wecare@patanjalifoods.co.in", [.2, .2, .94, .1, .88]),
        ]
        fields = parse_ocr_declarations("\n".join(r["text"] for r in rows), rows, "B", "Back Label")
        for key in ("productName", "netQuantity", "mrp", "manufactureDate", "expiryDate", "consumerCare"):
            with self.subTest(key=key):
                self.assertEqual(fields[key]["status"], "DETECTED", fields[key])
                self.assertGreaterEqual(fields[key]["confidence"], .75)
                self.assertEqual(fields[key]["confidenceEvidence"]["method"], "exact_value_ocr_evidence")
                self.assertEqual(normalize_extracted_data(fields)[key]["status"], "DETECTED")
        self.assertEqual(fields["netQuantity"]["value"], "225 g")
        self.assertEqual(fields["expiryDate"]["value"], "24-08-27")
        self.assertEqual(fields["consumerCare"]["value"], "18001804109 | wecare@patanjalifoods.co.in")

    def test_low_email_is_not_hidden_by_clear_phone(self):
        row = reading("Consumer Care: 18001804109 artifact wecare@patanjalifoods.co.in",
                      [.2, .2, .99, .05, .25])
        field = parse_ocr_declarations(row["text"], [row])["consumerCare"]
        self.assertEqual(field["status"], "NEEDS_REVIEW")
        self.assertLess(field["confidence"], .75)

    def test_numeric_prefixes_and_partial_email_cannot_confirm_value(self):
        for key, val, text in [
            ("netQuantity", "225 g", "Net Qty: 1225 g"),
            ("netQuantity", "225 g", "Net Qty: 225 9"),
            ("mrp", "₹55.00", "Rs. 155.00"),
            ("mrp", "₹55.00", "Rs. 55.50"),
            ("expiryDate", "24-08-27", "Expiry Date: 24-08-28"),
            ("consumerCare", "wecare@patanjalifoods.co.in", "wecare@patanjalifoods.co"),
        ]:
            with self.subTest(key=key, text=text):
                self.assertIsNone(exact_value_support(key, val, [
                    {"text": text, "confidence": .98}
                ]))

    def test_second_real_reading_recovers_exact_amount(self):
        row = reading("Net Qty: 225 g", [.2, .2, .52, .45])
        row["alternateReadings"] = [reading("Net Qty: 225 g", [.3, .3, .88, .85])]
        field = parse_ocr_declarations(row["text"], [row])["netQuantity"]
        self.assertEqual(field["status"], "DETECTED")
        self.assertEqual(field["confidence"], .85)

    def test_structural_ambiguity_stays_review(self):
        raw = "M.R.P. Rs. 55.00\nM.R.P. Rs. 75.00"
        rows = [reading(line, [.95, .95, .95]) for line in raw.splitlines()]
        field = parse_ocr_declarations(raw, rows)["mrp"]
        self.assertTrue(field["manualVerificationRequired"])
        self.assertEqual(field["status"], "NEEDS_REVIEW")

    def test_human_verification_does_not_fabricate_ocr_score(self):
        field = {"value": "225 g", "confidence": .55,
                 "status": "NEEDS_REVIEW", "manualVerificationRequired": True}
        before = evaluate_compliance({"netQuantity": field}, "FOOD_BEVERAGE")
        confirmed = {**field, "manualVerificationRequired": False,
                     "manualOverride": True, "isManualEdit": True}
        after = evaluate_compliance({"netQuantity": confirmed}, "FOOD_BEVERAGE")
        self.assertEqual(after["normalizedData"]["netQuantity"]["confidence"], .55)
        self.assertTrue(any("Net quantity" in check["explanation"] and check["status"] == "PASS"
                            for check in after["checks"]))
        self.assertTrue(any("55% OCR confidence" in check["explanation"] and check["status"] == "REVIEW"
                            for check in before["checks"]))


if __name__ == "__main__":
    unittest.main()
