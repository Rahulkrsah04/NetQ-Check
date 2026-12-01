# Ground Truth Draft Review Notes (`ground-truth.draft.json`)

**Base HEAD:** `926399b`  
**Status:** Draft for human review (do not merge into `manifest.json` until pending items below are verified against physical packaging).

## 1. Uncertain / Partially Obscured Fields Retained as `null`

- **`PRD-BENCH-001` (`multi-image/PRD-BENCH-001/1000346905.webp`, Back Label):**
  - `manufacturer`: Retained as `null`. Batch prefix `N` maps to unit `N)` in the `"Manufactured By:"` block, which is cut off/obscured at the pouch fold; leading letters of `...LIGN RETAIL TRADES PVT. LTD.` and `Anjaneya...` in `"Marketed By: AVENUE SUPERMARTS LTD. (ASL), ... Orchard Avenue, Opp. Hiranandani Foundation School, Powai, Mumbai, Pin - 400076, Maharashtra."` also have glare/small-print blur.
  - `countryOfOrigin`: Retained as `null` (not printed on visible panels).

- **`PRD-BENCH-002` (`multi-image/PRD-BENCH-002/1000346907.webp`, Back Label):**
  - `manufacturer`: Retained as `null`. Batch `P090779219` maps to unit `(P)`, which is tucked into the center pouch crease (`"...t Food Products Pvt. Ltd., ... Marg, Vikhroli (W), ...400083"` / `"...Pareshwar Enterprises LLP..."`); units `(U)` and `(K)` are readable on the right side.
  - `consumerCare`: Retained as `null`. Leftmost characters of `Registered Office and Executive Consumer Care Contact`, `Everest Food Products Pvt. Ltd. Krushal Centre, G.M. Road`, `Mumbai-400089`, `customercare@everestspices.com`, and `www.everestspices.com` are tucked into the center crease (phone `+91-22-25259915` is readable).
  - `countryOfOrigin`: Retained as `null` (`"PACKED IN INDIA"` is printed on the back panel; per draft rules, country of origin is not inferred from `"PACKED IN INDIA"`).
  - `netQuantity`: `"200g"` is clearly visible next to `"WEIGHT: 200g"` (`"NET"` is tucked in the center crease).

- **`PRD-BENCH-003` (`multi-image/PRD-BENCH-003/1000346909.webp`, Back Label):**
  - `countryOfOrigin`: Retained as `null` (not printed on visible panels).

## 2. Batch / Lot Numbers (Unsupported by Current `declarationMap` Schema)

`ground-truth.schema.json` enforces `additionalProperties: false` on `declarationMap` with 10 required fields and no `batchNumber` property. Observed values:
- `PRD-BENCH-001` (`1000346905.webp`): `N SB23H60095` (`Sa A2 06:18 L-533`)
- `PRD-BENCH-002` (`1000346907.webp`): `P090779219`
- `PRD-BENCH-003` (`1000346909.webp`): `TC26H04A`

## 3. Pending Human Review Checklist

1. Confirm `PRD-BENCH-001` (`1000346905.webp`) unit `N` manufacturer details and `Marketed By` building name from the physical pouch.
2. Confirm `PRD-BENCH-002` (`1000346907.webp`) unit `(P)` manufacturer address and full `consumerCare` wording from the physical pouch.
3. Replace `"verifiedBy": "pending-human-review"` with the actual human reviewer identifier(s) and date.
4. Perform an independent second-person review against the original packaging before setting `"doubleChecked": true`.
5. Complete a human compliance review before adding `expectedComplianceStatus` and `expectedAssessment` (both are intentionally omitted in the draft).
