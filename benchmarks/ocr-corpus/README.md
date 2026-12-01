# NetQ Check — OCR Benchmark Corpus

Reproducible image corpus and ground-truth specification for benchmarking NetQ Check OCR accuracy, fallback behavior, and execution latency under Legal Metrology (Packaged Commodities) Rules, 2011.

## 1. Directory Layout

- `ground-truth.schema.json` — JSON Schema (Draft 2020-12) governing `manifest.json`.
- `manifest.json` — Master corpus index (`datasetVersion` + `products` array).
- `clear/` — Sharp, evenly lit, upright (`0°`) product-label photographs.
- `blurry/` — Motion-blurred, out-of-focus, or low-resolution (`< 800px`) labels.
- `rotated/` — Sideways (`90°`, `270°`) and upside-down (`180°`) label captures.
- `low-contrast/` — Dark ink on saturated colored panels, white/light ink on dark backgrounds, or glare/shadow labels.
- `multi-image/` — Paired views belonging to the same SKU (`PRD-BENCH-<NNN>/`).
- `exif-cleaned/` — Dedicated storage for separate EXIF-stripped copies when privacy/GPS metadata removal is required (never overwrite originals).

## 2. Image IDs, Naming & Rotation Conventions

- **Product Group ID:** `PRD-BENCH-<NNN>` (e.g., `PRD-BENCH-001`).
- **Configured `categoryId` Values** (from `src/services/ruleEngine/productCategories.js`):
  - `FOOD_GROCERY` (Food & Grocery)
  - `BEVERAGES` (Beverages)
  - `PERSONAL_CARE` (Personal Care)
  - `COSMETICS` (Cosmetics)
  - `HOUSEHOLD` (Household Products)
  - `ELECTRICAL` (Electrical / Consumer Goods)
  - `GENERAL_PACKAGED` (Packaged General Goods)
  - `IMPORTED` (Imported Goods)
  - `OTHER` (Other)
- **Image ID:** `IMG-BENCH-<NNN>-<VIEW>[<SHOT>][_<VARIANT>]`
  - `<VIEW>`: `F` (Front Label), `B` (Back Label), `S` (Side Label), `T` (Top / Bottom), `O` (`Other` — angled/corner/fold views matching `labelSide: "Other"`).
  - `<SHOT>` (optional): integer shot index when multiple photos of the same face exist (e.g., `F1`, `F2`, `B1`).
  - `<VARIANT>` (optional): `0`, `90`, `180`, `270`, `BLUR`, `LOWC`.
  - **Filename:** `<imageId>.<ext>` (e.g., `IMG-BENCH-001-F.jpg`, `IMG-BENCH-001-F2.jpg`, `IMG-BENCH-001-O.jpg`, `IMG-BENCH-001-B1_90.jpg`, `IMG-BENCH-001-F_BLUR.jpg`, `IMG-BENCH-001-O_LOWC.jpg`).
- **Clockwise Rotation Convention:** Both `expectedRotation` (`0 | 90 | 180 | 270`) and the filename rotation suffixes (`_0`, `_90`, `_180`, `_270`) represent the **clockwise correction degrees** required to make the label text upright (e.g., a photo needing a `90°` clockwise turn to read upright uses `expectedRotation: 90` and suffix `_90`).

## 3. Per-Image Quality vs. Multi-Image Grouping

- `qualityCategory` is strictly a **per-image** optical/lighting classification: `clear`, `blurry`, `rotated`, or `low-contrast`.
- Multi-image is a **product grouping concept** represented by placing multiple image entries inside `productEntry.images` (and storing files under `multi-image/PRD-BENCH-<NNN>/`). Each individual image inside a multi-image product still carries its own `qualityCategory` (e.g., Front may be `clear`, Back may be `low-contrast`).
- `hasSmallPrint` (`boolean`) is an **independent attribute** marking labels containing `< 8pt` fine-print statutory declarations. A sharp, high-contrast label with fine print uses `qualityCategory: "clear"` and `hasSmallPrint: true`.

## 4. Original Asset Preservation, EXIF Copies & Checksums

- **Never overwrite or re-encode original photographs.** Store the unmodified original file at `file` and record its `sha256` checksum.
- **Privacy & PII:** Exclude personal receipts, customer addresses, order IDs, phone UI notifications, faces, and GPS metadata.
- **EXIF-Cleaned Copies:** If an original image contains GPS/device EXIF metadata that must be stripped before sharing, save the cleaned copy separately under `exif-cleaned/` (referenced by `exifCleanedFile`), compute its own `exifCleanedSha256`, and document the metadata-only change in `transformationNote`. The original `file` and `sha256` must remain independently recorded.
- **PowerShell SHA-256 Command:**
  ```powershell
  Get-FileHash "path\to\image.jpg" -Algorithm SHA256
  ```
  Store the full 64-character hexadecimal hash in `sha256` (and `exifCleanedSha256` when applicable).

## 5. Manual Ground-Truth Verification Protocol

1. **Blind Transcription:** Transcribe all 10 declarations (`productName`, `brand`, `netQuantity`, `mrp`, `manufacturer`, `manufactureDate`, `expiryDate`, `consumerCare`, `countryOfOrigin`, `unitSalePrice`) directly from the full-resolution image without running OCR first.
2. **Per-Image Visibility:** Set `visibleDeclarations.<field>` to `null` whenever a declaration is not physically printed on that specific label face.
3. **Product-Level Ground Truth & Conflicts:** Record expected fused declarations in `productGroundTruth`. Record `expectedConflicts` (`[]` when none exist) **only** for genuine disagreements between printed declarations across images (never for a field merely absent on one face).
4. **Optional Assessment Metadata:** `expectedComplianceStatus` and `expectedAssessment` are optional. **Omit both fields entirely** whenever no reliable human assessment has been completed — never use `null`, guessed values, or OCR extraction success as a substitute for legal assessment. When recorded, cite the actual verified ruleset or gazette reference used during review (do not invent unverified version strings), and note that this is screening ground truth rather than official legal certification.
5. **Independent Second-Person Verification:** During initial single-person transcription, always set `verification.doubleChecked` to `false`. Setting `verification.doubleChecked` to `true` is permitted **only** after an independent second reviewer verifies the transcription against the original packaging.

## 6. Contributor JSON Template (Documentation Example Only)

> **Note:** This snippet is documentation only — do **not** insert fabricated examples into `manifest.json`. Replace all placeholder values with verified observations, and omit `expectedComplianceStatus` / `expectedAssessment` if no human assessment was completed.

```json
{
  "productGroupId": "PRD-BENCH-001",
  "categoryId": "FOOD_GROCERY",
  "productGroundTruth": {
    "productName": "Example Whole Wheat Atta",
    "brand": "Example",
    "netQuantity": "5 kg",
    "mrp": "₹275.00",
    "manufacturer": "Example Foods Pvt. Ltd., Bhopal - 462001",
    "manufactureDate": "06/2026",
    "expiryDate": "12/2026",
    "consumerCare": "1800-123-4567 | care@example.in",
    "countryOfOrigin": "India",
    "unitSalePrice": "₹55.00 per kg"
  },
  "expectedComplianceStatus": "COMPLIANT",
  "expectedAssessment": {
    "rulesetVersion": "<verified-ruleset-or-gazette-reference>",
    "rationale": "All mandatory declarations printed clearly on Front/Back panels.",
    "reviewedBy": "qa-reviewer",
    "reviewedAt": "2026-11-28"
  },
  "expectedConflicts": [],
  "images": [
    {
      "imageId": "IMG-BENCH-001-F",
      "file": "multi-image/PRD-BENCH-001/IMG-BENCH-001-F.jpg",
      "labelSide": "Front Label",
      "qualityCategory": "clear",
      "hasSmallPrint": false,
      "expectedRotation": 0,
      "sha256": "0000000000000000000000000000000000000000000000000000000000000000",
      "verification": { "verifiedBy": "collector-1", "verifiedAt": "2026-11-28", "doubleChecked": false },
      "visibleDeclarations": {
        "productName": "Example Whole Wheat Atta",
        "brand": "Example",
        "netQuantity": "5 kg",
        "mrp": "₹275.00",
        "manufacturer": null,
        "manufactureDate": null,
        "expiryDate": null,
        "consumerCare": null,
        "countryOfOrigin": null,
        "unitSalePrice": null
      }
    },
    {
      "imageId": "IMG-BENCH-001-B1_90",
      "file": "multi-image/PRD-BENCH-001/IMG-BENCH-001-B1_90.jpg",
      "labelSide": "Back Label",
      "qualityCategory": "low-contrast",
      "hasSmallPrint": true,
      "expectedRotation": 90,
      "sha256": "1111111111111111111111111111111111111111111111111111111111111111",
      "verification": { "verifiedBy": "collector-1", "verifiedAt": "2026-11-28", "doubleChecked": false },
      "visibleDeclarations": {
        "productName": "Example Whole Wheat Atta",
        "brand": "Example",
        "netQuantity": "5 kg",
        "mrp": "₹275.00",
        "manufacturer": "Example Foods Pvt. Ltd., Bhopal - 462001",
        "manufactureDate": "06/2026",
        "expiryDate": "12/2026",
        "consumerCare": "1800-123-4567 | care@example.in",
        "countryOfOrigin": "India",
        "unitSalePrice": "₹55.00 per kg"
      }
    }
  ]
}
```
