# NetQ Check — Baseline OCR Benchmark Report

- **Dataset Version:** `1.0.0`
- **Git HEAD:** `926399b`
- **Runner Mode:** `browser-chromium`
- **Executed At:** `2026-11-29T17:34:54.875Z`
- **Browser / Runtime:** Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.7977.167 Safari/537.36 Antigravity/2.34.0
- **Note:** OCR benchmark metrics measure extraction fidelity against draft ground truth and do not constitute legal compliance certification.

## Summary Metrics

- **Images:** 6/6 succeeded (0 failed)
- **Rotation Accuracy:** 4/6 (66.7%)
- **Mean Latency:** 17228 ms/image · 34457 ms/product
- **Excluded Null Fields:** 30 (per-image) · 6 (per-product)
- **Language Limitations (non-English / Devanagari):** 1 (per-image) · 0 (per-product)

| Scope | Denominator | Coverage | Exact Match | Normalized Match | Mean CER | Mean WER |
|---|---:|---:|---:|---:|---:|---:|
| Per-Image Micro | 30 fields | 16.7% | 0.0% | 3.3% | 0.954 | 1.025 |
| Per-Image Macro | 6 images | 23.8% | 0.0% | 2.4% | 0.937 | 1.003 |
| Per-Product Fused Micro | 24 fields | 25.0% | 0.0% | 4.2% | 1.000 | 1.125 |
| Per-Product Fused Macro | 3 products | 26.8% | 0.0% | 4.8% | 0.992 | 1.129 |

## Product & Image Breakdown

### PRD-BENCH-001 (FOOD_GROCERY) — 46617 ms
- Fused Coverage: 37.5% | Exact: 0.0% | Normalized: 0.0% | Excluded Null: 2

| Field | Ground Truth | Extracted | Conf | Exact | Norm | CER | WER | Excluded |
|---|---|---|---:|:---:|:---:|---:|---:|:---:|
| productName | JEERA - 200 g | _ . a — oo Tea » GaN ies ARI X ASTI 3 | 60% | FAIL | FAIL | 2.538 | 3.250 | No |
| brand | D Mart Premia | _ | 55% | FAIL | FAIL | 1.000 | 1.000 | No |
| netQuantity | 200 g | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| mrp | ₹ 95.00 | ₹23 | 65% | FAIL | FAIL | 0.857 | 1.000 | No |
| manufacturer | `null` | `null` | 0% | - | - | N/A | N/A | Yes |
| manufactureDate | 23/08/26 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| expiryDate | 21/12/26 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| consumerCare | For Feedback/Suggestions, Please Contact Consumer Care Executive At 'Marketed By' Address Email: suggestion@dmartindia.com Phone No.: 022-71230555 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| countryOfOrigin | `null` | `null` | 0% | - | - | N/A | N/A | Yes |
| unitSalePrice | ₹ 0.48 Per g | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |

- **IMG-BENCH-001-F** (`multi-image/PRD-BENCH-001/1000346904.webp`, Front Label): status=OK, rot=0°/0°, passes=3, latency=13507 ms, coverage=0.0%, normMatch=0.0%
- **IMG-BENCH-001-B_90** (`multi-image/PRD-BENCH-001/1000346905.webp`, Back Label): status=OK, rot=0°/90°, passes=3, latency=33109 ms, coverage=28.6%, normMatch=0.0%

### PRD-BENCH-002 (FOOD_GROCERY) — 28551 ms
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

- **IMG-BENCH-002-F_90** (`multi-image/PRD-BENCH-002/1000346906.webp`, Front Label): status=OK, rot=90°/90°, passes=6, latency=10390 ms, coverage=100.0%, normMatch=0.0%
- **IMG-BENCH-002-B** (`multi-image/PRD-BENCH-002/1000346907.webp`, Back Label): status=OK, rot=0°/0°, passes=3, latency=18160 ms, coverage=14.3%, normMatch=14.3%

### PRD-BENCH-003 (FOOD_GROCERY) — 28202 ms
- Fused Coverage: 0.0% | Exact: 0.0% | Normalized: 0.0% | Excluded Null: 1

| Field | Ground Truth | Extracted | Conf | Exact | Norm | CER | WER | Excluded |
|---|---|---|---:|:---:|:---:|---:|---:|:---:|
| productName | Nutrela SOYA CHUNKS | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| brand | Nutrela | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| netQuantity | 225 g (200g+25g)* | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| mrp | Rs. 55.00 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| manufacturer | Manufactured & Marketed By : Patanjali Foods Limited, (TC) Talawali Chanda, A.B. Road, P.O. Mangliya, Indore, Madhya Pradesh-453771 Lic.No.10012026000040 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| manufactureDate | 25/08/26 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| expiryDate | 24/08/27 | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| consumerCare | For Consumer Care Contact : Manager-Marketing, Patanjali Foods Limited, 616, Tulsiani Chambers, Nariman Point, Mumbai-400021, Maharashtra. 18001804109 wecare@patanjalifoods.co.in www.nutrelahealth.com | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |
| countryOfOrigin | `null` | `null` | 0% | - | - | N/A | N/A | Yes |
| unitSalePrice | Rs. 0.28/g | `null` | 0% | FAIL | FAIL | 1.000 | 1.000 | No |

- **IMG-BENCH-003-F_180** (`multi-image/PRD-BENCH-003/1000346908.webp`, Front Label): status=OK, rot=180°/180°, passes=6, latency=10543 ms, coverage=0.0%, normMatch=0.0%
- **IMG-BENCH-003-B_180** (`multi-image/PRD-BENCH-003/1000346909.webp`, Back Label): status=OK, rot=0°/180°, passes=3, latency=17658 ms, coverage=0.0%, normMatch=0.0%
