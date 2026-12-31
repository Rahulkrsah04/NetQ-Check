"""Regressions for isolated printed rows; no private sample photos are stored."""
import unittest
from parser import parse_ocr_declarations
from parser.region_evidence import verified_date_pair, verified_promo_quantity
from normalization import normalize_extracted_data


def row(text, conf, x, y, w=12, h=1.1, **meta):
    return {"text":text,"confidence":conf,"bbox":{"x":x,"y":y,"width":w,"height":h},**meta}


def date_rows():
    return [
        row("Date:",.94,10,70),
        row("Use by Date:",.92,10,72),
        # Cross-column OCR associates incorrect date digits with the heading.
        row("by Dat 18-09-26",.84,10,71,40,1.2),
        row("15-09-26",.56,40,71,source="dot_matrix_roi"),
        row("14-0927",.60,40,72.4,source="dot_matrix_roi"),
        row("15/09/26",.74,39.5,70.9,13,1.35,source="focused_date",dateRow=0,variant="dots"),
        row("15-0926",.80,39.5,70.9,13,1.35,source="focused_date",dateRow=0,variant="shear"),
        row("14-09-27.",.55,39.5,72.3,13,1.35,source="focused_date",dateRow=1,variant="dots"),
        row("14-0927",.49,39.5,72.3,13,1.35,source="focused_date",dateRow=1,variant="shear"),
    ]


class RegionEvidenceTests(unittest.TestCase):
    def test_correct_isolated_dates_override_mixed_column_guess(self):
        lines=date_rows()
        out=parse_ocr_declarations("\n".join(r["text"] for r in lines),lines,"B","Back Label")
        for key,value in (("manufactureDate","15-09-26"),("expiryDate","14-09-27")):
            with self.subTest(key=key):
                self.assertEqual(out[key]["value"],value)
                self.assertEqual(out[key]["status"],"DETECTED")
                self.assertEqual(out[key]["confidenceEvidence"]["method"],"isolated_date_row_consensus")
                self.assertEqual(normalize_extracted_data(out)[key]["status"],"DETECTED")
                self.assertLess(out[key]["confidence"],1)
    def test_date_conflict_cannot_be_promoted(self):
        lines=date_rows()+[row("19-09-27",.84,39.5,72.3,13,1.35,source="focused_date",dateRow=1,variant="alternate")]
        self.assertIsNone(verified_date_pair(lines,"\n".join(r["text"] for r in lines),{}))
    def test_invalid_calendar_date_and_missing_recheck_not_promoted(self):
        lines=date_rows()
        lines=[r for r in lines if r.get("dateRow")!=1]
        self.assertIsNone(verified_date_pair(lines,"\n".join(r["text"] for r in lines),{}))
        lines=date_rows()
        for r in lines:
            r["text"]=r["text"].replace("14-09","31-02")
        self.assertIsNone(verified_date_pair(lines,"\n".join(r["text"] for r in lines),{}))
    def test_explicit_different_date_is_not_overwritten(self):
        lines=date_rows()
        self.assertIsNone(verified_date_pair(lines,"\n".join(r["text"] for r in lines),{"expiryDate":{"dateEvidence":"explicit_label","value":"12-09-27"}}))
    def test_promo_quantity_requires_matching_total_and_observed_gram(self):
        lines=date_rows()+[
            row("330 of 3009+309",.53,40,67,24,1.3,wordEvidence=[{"text":"330","confidence":.94}]),
            row("330 af 3009+309",.55,39,66.9,26,1.6,source="focused_quantity",wordEvidence=[{"text":"330","confidence":.93}]),
            row("Bes of 300g+309",.54,39,66.9,26,1.6,source="focused_quantity"),
        ]
        result=verified_promo_quantity(lines,"")
        self.assertEqual(result["value"],"330 g")
        self.assertGreaterEqual(result["confidence"],.75)
        lines[-1]["text"]="Bes of 3009+309"
        self.assertIsNone(verified_promo_quantity(lines,""))
        lines[-1]["text"]="Bes of 300g+209"
        self.assertIsNone(verified_promo_quantity(lines,""))
    def test_front_identity_direct_re_read(self):
        lines=[row("Tata",.91,25,20,50,10,source="focused_identity"),
               row("IODISED SALT",.93,25,33,50,4,source="focused_identity"),
               row("IODISEDSALT",.50,25,33,50,4)]
        out=parse_ocr_declarations("\n".join(r["text"] for r in lines),lines,"F","Front Label")
        self.assertEqual(out["brand"]["status"],"DETECTED")
        self.assertEqual(out["productName"]["status"],"DETECTED")


if __name__=="__main__":
    unittest.main()
