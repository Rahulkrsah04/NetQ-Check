"""Pure parser/fusion regressions for evidence-supported detection confidence."""
import unittest

from parser import parse_ocr_declarations, fuse_multi_image_declarations
from normalization import normalize_extracted_data


def read_label(lines, side, image_id):
    records = [
        {"text": text, "confidence": confidence, "bbox": {"x": 20, "y": 10 + i * 3, "width": 50, "height": 2}}
        for i, (text, confidence) in enumerate(lines)
    ]
    parsed = parse_ocr_declarations("\n".join(row["text"] for row in records), records, image_id, side)
    return {"sourceImageId": image_id, "sourceImageType": side, "extractedData": parsed}


class ConfidenceEvidenceTests(unittest.TestCase):
    def test_observed_nutrela_front_and_back_corroborate_title_and_brand(self):
        front = read_label([("Nutrela’", .6877), ("SOYAIGHUNKS", .4861)], "Front Label", "F")
        back = read_label([
            ("Nutrela’ fi", .6599),
            ("Nutrela Soya", .9447),
            ("Mini Chunks", .964),
            ("Ruins ne ee NUtrela", .396),
            ("Ti 25 Le SOYA CHUNKS |", .42),
        ], "Back Label", "B")
        self.assertLess(front["extractedData"]["productName"]["confidence"], .75)
        fused = fuse_multi_image_declarations([front, back])["unifiedData"]
        self.assertEqual(fused["productName"]["value"], "Nutrela SOYA Chunks")
        self.assertEqual(fused["brand"]["value"], "Nutrela")
        for key in ("productName", "brand"):
            record = fused[key]
            self.assertGreaterEqual(record["confidence"], .75)
            self.assertEqual(record["status"], "DETECTED")
            self.assertEqual(record["sourceImageId"], "F")
            self.assertEqual(record["confidenceEvidence"]["supportingSourceImageId"], "B")
            self.assertNotIn("identityEvidence", record)
            self.assertEqual(normalize_extracted_data(fused)[key]["status"], "DETECTED")

    def test_brand_at_30_percent_can_be_corroborated_before_ranking(self):
        front = read_label([("Nutrela", .30), ("SOYA CHUNKS", .86)], "Front Label", "F")
        back = read_label([("Nutrela", .90), ("SOYA CHUNKS", .80)], "Back Label", "B")
        fused = fuse_multi_image_declarations([front, back])["unifiedData"]
        self.assertEqual(fused["brand"]["sourceImageId"], "F")
        self.assertEqual(fused["brand"]["status"], "DETECTED")
        self.assertGreaterEqual(fused["brand"]["confidence"], .75)
        self.assertEqual(fused["brand"]["confidenceEvidence"]["originalConfidence"], .30)

    def test_fresh_resized_ocr_reads_commodity_and_logo_at_different_confidence(self):
        front = read_label([("Nutrela’", .1232), ("SOYAIGHUNKS", .80)], "Front Label", "F")
        back = read_label([("Nutrela", .925), ("Nutrela Soya", .9479), ("Ta 25 be OVA CHUNKS |", .4361)], "Back Label", "B")
        fused = fuse_multi_image_declarations([front, back])["unifiedData"]
        self.assertEqual(fused["productName"]["value"], "Nutrela SOYA Chunks")
        self.assertEqual(fused["productName"]["status"], "DETECTED")
        self.assertEqual(fused["productName"]["confidenceEvidence"]["method"], "cross_label_title_components")
        self.assertEqual(fused["brand"]["status"], "DETECTED")
        self.assertGreaterEqual(fused["brand"]["confidence"], .75)

    def test_different_variant_cannot_confirm_repaired_title(self):
        front = read_label([("Nutrela", .69), ("SOYAIGHUNKS", .48)], "Front Label", "F")
        back = read_label([("Nutrela", .90), ("Soya Mini Chunks", .90)], "Back Label", "B")
        fused = fuse_multi_image_declarations([front, back])["unifiedData"]
        self.assertEqual(fused["productName"]["value"], "Nutrela SOYA Chunks")
        self.assertLess(fused["productName"]["confidence"], .75)
        self.assertTrue(fused["productName"]["manualVerificationRequired"])

    def test_same_image_and_no_support_do_not_inflate_title(self):
        front = read_label([("Nutrela", .69), ("SOYAIGHUNKS", .48)], "Front Label", "F")
        duplicate = read_label([("Nutrela", .92), ("SOYA CHUNKS", .92)], "Back Label", "F")
        first = fuse_multi_image_declarations([front])["unifiedData"]["productName"]
        self.assertLess(first["confidence"], .75)
        # Same source ID is rejected by the corroboration helper.
        from parser.confidence_evidence import corroborate_identity
        support = [{
            "sourceImageId": "F", "sourceImageType": "Back Label",
            "lines": duplicate["extractedData"]["productName"]["identityEvidence"],
        }]
        self.assertEqual(corroborate_identity("productName", first, support), first)

    def test_valid_expiry_pair_uses_context_not_raw_line_score_alone(self):
        label = read_label([
            ("Pkg. Date:", .95), ("Use by Date:", .95),
            ("25-08-26", .80), ("24-08-27", .64),
        ], "Back Label", "B")
        expiry = label["extractedData"]["expiryDate"]
        self.assertEqual(expiry["value"], "24-08-27")
        self.assertGreaterEqual(expiry["confidence"], .75)
        self.assertEqual(expiry["status"], "DETECTED")
        self.assertEqual(expiry["confidenceEvidence"]["originalConfidence"], .64)

    def test_explicit_valid_expiry_and_low_unreliable_values(self):
        for score, detected in [(.64, True), (.30, False)]:
            r = read_label([("Expiry Date: 24-08-27", score)], "Back Label", "B")["extractedData"]["expiryDate"]
            self.assertEqual(r["status"] == "DETECTED", detected)
        invalid = read_label([("Expiry Date: 31-02-27", .64)], "Back Label", "B")["extractedData"]["expiryDate"]
        self.assertNotIn("confidenceEvidence", invalid)
        self.assertLess(invalid["confidence"], .75)
        ambiguous = read_label([
            ("Pkg. Date:", .95), ("Use by Date:", .95),
            ("25-08-26", .8), ("24-08-27", .64), ("25-08-28", .64)
        ], "Back Label", "B")["extractedData"]["expiryDate"]
        self.assertLess(ambiguous["confidence"], .75)
        self.assertNotIn("confidenceEvidence", ambiguous)
        absent = read_label([("Expiry Date:", .99)], "Back Label", "B")["extractedData"]["expiryDate"]
        self.assertIsNone(absent["value"])
        self.assertEqual(absent["confidence"], 0)

if __name__ == "__main__":
    unittest.main()
