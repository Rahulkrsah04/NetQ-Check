# NetQ Check — Baseline OCR Benchmark Report

- **Dataset Version:** `1.0.0`
- **Git HEAD:** `926399b`
- **Runner Mode:** `browser-chromium`
- **Executed At:** `2026-11-29T17:48:02.969Z`
- **Browser / Runtime:** Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.7977.167 Safari/537.36 Antigravity/2.34.0
- **Note:** OCR benchmark metrics measure extraction fidelity against draft ground truth and do not constitute legal compliance certification.

## Summary Metrics

- **Images:** 6/6 succeeded (0 failed)
- **Rotation Accuracy:** 6/6 (100.0%)
- **Mean Latency:** 22771 ms/image · 45543 ms/product
- **Excluded Null Fields:** 30 (per-image) · 6 (per-product)
- **Language Limitations (non-English / Devanagari):** 1 (per-image) · 0 (per-product)

| Scope | Denominator | Coverage | Exact Match | Normalized Match | Mean CER | Mean WER |
|---|---:|---:|---:|---:|---:|---:|
| Per-Image Micro | 30 fields | 46.7% | 6.7% | 13.3% | 0.856 | 1.002 |
| Per-Image Macro | 6 images | 42.1% | 4.8% | 9.5% | 0.866 | 0.979 |
| Per-Product Fused Micro | 24 fields | 58.3% | 8.3% | 16.7% | 0.814 | 1.002 |
| Per-Product Fused Macro | 3 products | 57.3% | 8.3% | 17.3% | 0.804 | 1.000 |

## Product & Image Breakdown

### PRD-BENCH-001 (FOOD_GROCERY) — 51442 ms
- Fused Coverage: 62.5% | Exact: 25.0% | Normalized: 37.5% | Excluded Null: 2

| Field | Ground Truth | Extracted | Conf | Exact | Norm | CER | WER | Excluded |
|---|---|---|---:|:---:|:---:|---:|---:|:---:|
| productName | JEERA - 200 g | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| brand | D Mart Premia | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| netQuantity | 200 g | 2 L | 85% | FAIL | FAIL | 0.600 | 1.000 | No |
| mrp | ₹ 95.00 | ₹95.00 | 95% | FAIL | PASS | 0.143 | 1.000 | No |
| manufacturer | `null` | Address A: vay g FEA) a 4, Bb fil suggestion@dmartindia.com K% 4 Co WA \|=, BR Prono. 122-71230555 RS, WY ropa ms = ol : : \|. | 92% | - | - | N/A | N/A | Yes |
| manufactureDate | 23/08/26 | 23/08/26 | 90% | PASS | PASS | 0.000 | 0.000 | No |
| expiryDate | 21/12/26 | 21/12/26 | 90% | PASS | PASS | 0.000 | 0.000 | No |
| consumerCare | For Feedback/Suggestions, Please Contact Consumer Care Executive At 'Marketed By' Address Email: suggestion@dmartindia.com Phone No.: 022-71230555 | suggestion@dmartindia.com | 85% | FAIL | FAIL | 0.829 | 0.938 | No |
| countryOfOrigin | `null` | `null` | 0% | - | - | N/A | N/A | Yes |
| unitSalePrice | ₹ 0.48 Per g | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |

- **IMG-BENCH-001-F** (`multi-image/PRD-BENCH-001/1000346904.webp`, Front Label): status=OK, rot=0°/0°, passes=6, latency=29994 ms, coverage=0.0%, normMatch=0.0%
- **IMG-BENCH-001-B_90** (`multi-image/PRD-BENCH-001/1000346905.webp`, Back Label): status=OK, rot=90°/90°, passes=6, latency=21447 ms, coverage=71.4%, normMatch=42.9%

### PRD-BENCH-002 (FOOD_GROCERY) — 28208 ms
- Fused Coverage: 42.9% | Exact: 0.0% | Normalized: 14.3% | Excluded Null: 3

| Field | Ground Truth | Extracted | Conf | Exact | Norm | CER | WER | Excluded |
|---|---|---|---:|:---:|:---:|---:|---:|:---:|
| productName | EVEREST Turmeric Farm Fresh, Golden Yellow Turmeric Powder | Lhe 2S Jam Fresh, Golden Yellow Turmeric Powder Irie PR aes | 80% | FAIL | FAIL | 0.500 | 0.750 | No |
| brand | Everest | Lhe | 75% | FAIL | FAIL | 0.857 | 1.000 | No |
| netQuantity | 200g | 200 g | 96% | FAIL | PASS | 0.250 | 2.000 | No |
| mrp | ₹ 100.00 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| manufacturer | `null` | pes emmrmmrma===l IN INDIA Food Products Pvt. Ltd. (U)Everest Food Products PY., SF RT \| Ey: Marg, Vikhroli (W), ~~ Survey No. 40, Gangadevi Road, J mm KEEP IT IN A Cog D083, Palgam-396170, Tal: Umbergas, 77 BRA * fisaf Soars, fat | 92% | - | - | N/A | N/A | Yes |
| manufactureDate | SEP26 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| expiryDate | NOV27 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| consumerCare | `null` | Tcare@everestspices.com | 85% | - | - | N/A | N/A | Yes |
| countryOfOrigin | `null` | `null` | 0% | - | - | N/A | N/A | Yes |
| unitSalePrice | ₹ 0.50/g | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |

- **IMG-BENCH-002-F_90** (`multi-image/PRD-BENCH-002/1000346906.webp`, Front Label): status=OK, rot=90°/90°, passes=6, latency=10286 ms, coverage=100.0%, normMatch=0.0%
- **IMG-BENCH-002-B** (`multi-image/PRD-BENCH-002/1000346907.webp`, Back Label): status=OK, rot=0°/0°, passes=3, latency=17922 ms, coverage=14.3%, normMatch=14.3%

### PRD-BENCH-003 (FOOD_GROCERY) — 56980 ms
- Fused Coverage: 66.7% | Exact: 0.0% | Normalized: 0.0% | Excluded Null: 1

| Field | Ground Truth | Extracted | Conf | Exact | Norm | CER | WER | Excluded |
|---|---|---|---:|:---:|:---:|---:|---:|:---:|
| productName | Nutrela SOYA CHUNKS | What: RPI Patanjali Foods Limited, 5 | 60% | FAIL | FAIL | 1.684 | 2.000 | No |
| brand | Nutrela | What: | 55% | FAIL | FAIL | 1.000 | 1.000 | No |
| netQuantity | 225 g (200g+25g)* | 3 L | 85% | FAIL | FAIL | 0.941 | 1.000 | No |
| mrp | Rs. 55.00 | ₹4 | 95% | FAIL | FAIL | 1.000 | 1.000 | No |
| manufacturer | Manufactured & Marketed By : Patanjali Foods Limited, (TC) Talawali Chanda, A.B. Road, P.O. Mangliya, Indore, Madhya Pradesh-453771 Lic.No.10012026000040 | Wheat \| 12 Patanjali Foods Limited,, or iaentificat of packaging unit, see unit X, Milk i} fit ove diarscierioflbek, RITIONAL INFORMATION (TC) Talawali Chanda A.B. R d | 92% | FAIL | FAIL | 0.902 | 1.421 | No |
| manufactureDate | 25/08/26 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| expiryDate | 24/08/27 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| consumerCare | For Consumer Care Contact : Manager-Marketing, Patanjali Foods Limited, 616, Tulsiani Chambers, Nariman Point, Mumbai-400021, Maharashtra. 18001804109 wecare@patanjalifoods.co.in www.nutrelahealth.com | 18001804109 \| wecare@patanjalifoods.co | 90% | FAIL | FAIL | 0.830 | 0.947 | No |
| countryOfOrigin | `null` | `null` | 0% | - | - | N/A | N/A | Yes |
| unitSalePrice | Rs. 0.28/g | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |

- **IMG-BENCH-003-F_180** (`multi-image/PRD-BENCH-003/1000346908.webp`, Front Label): status=OK, rot=180°/180°, passes=6, latency=16285 ms, coverage=0.0%, normMatch=0.0%
- **IMG-BENCH-003-B_180** (`multi-image/PRD-BENCH-003/1000346909.webp`, Back Label): status=OK, rot=180°/180°, passes=6, latency=40694 ms, coverage=66.7%, normMatch=0.0%
