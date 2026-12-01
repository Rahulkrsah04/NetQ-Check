// ============================================================
// NetQ Check — Phase 7B.3.4.14 OCR Noise Rejection & Fusion Guard
// Regression suite covering parser noise filtering & fusion safety.
// ============================================================

import assert from 'assert';
import {
  assessDeclarationValueQuality,
  extractProductNameAndBrand,
} from '../ocr/realOcrParser.js';
import { fuseMultiImageScan } from '../inspection/dataFusionService.js';

export async function runPhase7B3_4_14Tests() {
  let passed = 0;
  let failed = 0;

  async function runTest(name, fn) {
    try {
      await fn();
      console.log(`  ✓ ${name}`);
      passed++;
    } catch (err) {
      console.error(`  ✕ ${name}`);
      console.error(`    ${err.message}`);
      failed++;
    }
  }

  console.log('\n--- Running Phase 7B.3.4.14 OCR Noise Rejection & Fusion Guard Tests ---');

  await runTest('1. D-Mart-style gibberish productName is rejected', () => {
    const gibberish = '_ . a — oo Tea » GaN ies ARI X ASTI 3';
    const check = assessDeclarationValueQuality('productName', gibberish, 0.6);
    assert.strictEqual(check.isValid, false);

    const parsed = extractProductNameAndBrand(gibberish);
    assert.strictEqual(parsed.productName.value, null);
  });

  await runTest('2. Single-symbol and trailing-colon fragment brands are rejected', () => {
    assert.strictEqual(assessDeclarationValueQuality('brand', '_', 0.55).isValid, false);
    assert.strictEqual(assessDeclarationValueQuality('brand', 'What:', 0.55).isValid, false);
    assert.strictEqual(assessDeclarationValueQuality('brand', '?', 0.60).isValid, false);
  });

  await runTest('3. Valid short brands 3M and LG survive noise rejection', () => {
    const brand3M = assessDeclarationValueQuality('brand', '3M', 0.85);
    const brandLG = assessDeclarationValueQuality('brand', 'LG', 0.85);
    assert.strictEqual(brand3M.isValid, true);
    assert.strictEqual(brandLG.isValid, true);
  });

  await runTest('4. Valid MRP, dates, net quantity, and unit sale price are not rejected', () => {
    assert.strictEqual(assessDeclarationValueQuality('mrp', '₹ 95.00', 0.95).isValid, true);
    assert.strictEqual(assessDeclarationValueQuality('manufactureDate', '23/08/26', 0.90).isValid, true);
    assert.strictEqual(assessDeclarationValueQuality('expiryDate', 'SEP26', 0.90).isValid, true);
    assert.strictEqual(assessDeclarationValueQuality('netQuantity', '200 g', 0.95).isValid, true);
    assert.strictEqual(assessDeclarationValueQuality('unitSalePrice', '₹ 0.48 Per g', 0.88).isValid, true);
  });

  await runTest('5. Valid email and phone consumerCare declarations survive', () => {
    assert.strictEqual(assessDeclarationValueQuality('consumerCare', 'suggestion@dmartindia.com', 0.85).isValid, true);
    assert.strictEqual(assessDeclarationValueQuality('consumerCare', '022-71230555', 0.85).isValid, true);
    assert.strictEqual(assessDeclarationValueQuality('consumerCare', '18001804109', 0.90).isValid, true);
  });

  await runTest('6. Low-confidence but plausible values are flagged for manual review instead of discarded', () => {
    const lowConfValid = assessDeclarationValueQuality('productName', 'Everest Turmeric Powder', 0.62);
    assert.strictEqual(lowConfValid.isValid, true);
    assert.strictEqual(lowConfValid.needsReview, true);
  });

  await runTest('7. Fusion prefers valid candidates over noisy candidates and preserves rejected raw evidence', () => {
    const fusedWithOnlyNoise = fuseMultiImageScan([
      {
        imageId: 'IMG-BACK',
        imageType: 'Back Label',
        extractedData: {
          productName: { value: '_ . a — oo Tea » GaN ies ARI X ASTI 3', confidence: 0.90 },
          brand: { value: '_', confidence: 0.90 },
          mrp: { value: '₹ 95.00', confidence: 0.95 },
        },
      },
    ]);

    assert.strictEqual(fusedWithOnlyNoise.unifiedData.productName.value, null);
    assert.strictEqual(fusedWithOnlyNoise.unifiedData.productName.rejectedAsNoise, true);
    assert.strictEqual(fusedWithOnlyNoise.unifiedData.productName.originalValue, '_ . a — oo Tea » GaN ies ARI X ASTI 3');
    assert.strictEqual(fusedWithOnlyNoise.unifiedData.brand.value, null);
    assert.strictEqual(fusedWithOnlyNoise.unifiedData.mrp.value, '₹ 95.00');
    assert(fusedWithOnlyNoise.rejectedCandidates.length === 2);

    const fusedPreferValid = fuseMultiImageScan([
      {
        imageId: 'IMG-BACK',
        imageType: 'Back Label',
        extractedData: {
          productName: { value: '_ . a — oo Tea » GaN ies ARI X ASTI 3', confidence: 0.95 },
        },
      },
      {
        imageId: 'IMG-FRONT',
        imageType: 'Front Label',
        extractedData: {
          productName: { value: 'D Mart Premia Jeera', confidence: 0.80 },
        },
      },
    ]);
    assert.strictEqual(fusedPreferValid.unifiedData.productName.value, 'D Mart Premia Jeera');
    assert.strictEqual(fusedPreferValid.unifiedData.productName.sourceImageId, 'IMG-FRONT');
  });

  await runTest('8. Existing front/back multi-image fusion behavior remains intact', () => {
    const fused = fuseMultiImageScan([
      {
        imageId: 'IMG-F',
        imageType: 'Front Label',
        extractedData: {
          productName: { value: 'Everest Turmeric Powder', confidence: 0.88 },
          brand: { value: 'Everest', confidence: 0.85 },
        },
      },
      {
        imageId: 'IMG-B',
        imageType: 'Back Label',
        extractedData: {
          netQuantity: { value: '200 g', confidence: 0.96 },
          mrp: { value: '₹ 100.00', confidence: 0.94 },
        },
      },
    ]);
    assert.strictEqual(fused.hasConflicts, false);
    assert.strictEqual(fused.unifiedData.productName.value, 'Everest Turmeric Powder');
    assert.strictEqual(fused.unifiedData.netQuantity.value, '200 g');
    assert.strictEqual(fused.unifiedData.mrp.value, '₹ 100.00');
  });

  await runTest('9. Conflict detection and source attribution remain intact', () => {
    const conflicted = fuseMultiImageScan([
      {
        imageId: 'IMG-F',
        imageType: 'Front Label',
        extractedData: { mrp: { value: '₹ 95.00', confidence: 0.92 } },
      },
      {
        imageId: 'IMG-B',
        imageType: 'Back Label',
        extractedData: { mrp: { value: '₹ 125.00', confidence: 0.94 } },
      },
    ]);
    assert.strictEqual(conflicted.hasConflicts, true);
    assert.strictEqual(conflicted.unifiedData.mrp.conflictDetected, true);
    assert.strictEqual(conflicted.unifiedData.mrp.manualVerificationRequired, true);
  });

  console.log(`Phase 7B.3.4.14 Results: ${passed}/${passed + failed} Passed`);
  return { passed, failed };
}

if (process.argv[1] && process.argv[1].endsWith('phase7b3_4_14.test.js')) {
  runPhase7B3_4_14Tests().then(({ failed }) => {
    process.exit(failed > 0 ? 1 : 0);
  });
}
