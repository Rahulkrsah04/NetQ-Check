// ============================================================
// NetQ Check — Phase 7B.3.4.15 Statutory Field False-Positive
// Validation Regression Suite
// ============================================================

import assert from 'assert';
import {
  assessDeclarationValueQuality,
  extractMRP,
  extractNetQuantity,
  extractProductNameAndBrand,
} from '../ocr/realOcrParser.js';
import { fuseMultiImageScan } from '../inspection/dataFusionService.js';
import { runComplianceCheck } from '../complianceEngine.js';

const FULL_COMPLIANT_BASE = {
  productName: { value: 'Everest Turmeric Powder', confidence: 0.92, manualVerificationRequired: false },
  netQuantity: { value: '200 g', confidence: 0.95 },
  mrp: { value: '₹100.00 (Inclusive of all taxes)', confidence: 0.95 },
  manufacturer: { value: 'Everest Food Products Pvt. Ltd., Mumbai 400089', confidence: 0.90 },
  manufactureDate: { value: '09/2026', confidence: 0.90 },
  consumerCare: { value: 'Helpline: 1800-123-4567, email: customercare@everestspices.com', confidence: 0.90 },
  unitSalePrice: { value: 'Rs. 500 per kg', confidence: 0.90 },
  batchNumber: { value: 'B.No. P090779219', confidence: 0.90 },
};

export async function runPhase7B3_4_15Tests() {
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

  console.log('\n--- Running Phase 7B.3.4.15 Statutory Field Validation Tests ---');

  await runTest('1. Valid MRP values (₹ 95.00, Rs. 55.00, ₹5.00) pass without false review flags', () => {
    assert.deepStrictEqual(assessDeclarationValueQuality('mrp', '₹ 95.00', 0.95), {
      isValid: true,
      needsReview: false,
      reason: null,
    });
    assert.deepStrictEqual(assessDeclarationValueQuality('mrp', 'Rs. 55.00', 0.95), {
      isValid: true,
      needsReview: false,
      reason: null,
    });
    assert.deepStrictEqual(assessDeclarationValueQuality('mrp', '₹5.00', 0.95), {
      isValid: true,
      needsReview: false,
      reason: null,
    });
  });

  await runTest('2. Incomplete single-digit MRP "₹4" routes to NEEDS_REVIEW and malformed MRPs fail', () => {
    const quality4 = assessDeclarationValueQuality('mrp', '₹4', 0.95);
    assert.strictEqual(quality4.isValid, true);
    assert.strictEqual(quality4.needsReview, true);

    const extracted4 = extractMRP('MRP: ₹4');
    assert.strictEqual(extracted4.packageMRP, '₹4');
    assert.strictEqual(extracted4.isAmbiguous, true);
    assert(extracted4.confidence < 0.75);

    const fused = fuseMultiImageScan([
      { imageId: 'IMG-1', imageType: 'Back Label', extractedData: { mrp: { value: '₹4', confidence: 0.95 } } },
    ]);
    assert.strictEqual(fused.unifiedData.mrp.manualVerificationRequired, true);

    const comp = runComplianceCheck({
      extractedData: { ...FULL_COMPLIANT_BASE, mrp: fused.unifiedData.mrp },
      productCategory: 'FOOD_GROCERY',
    });
    assert.strictEqual(comp.overallStatus, 'NEEDS_REVIEW');
    assert.strictEqual(comp.checks.find((c) => c.dataKey === 'mrp').status, 'REVIEW');

    // Malformed / zero MRPs
    assert.strictEqual(assessDeclarationValueQuality('mrp', '₹0', 0.90).isValid, false);
    assert.strictEqual(assessDeclarationValueQuality('mrp', 'abc', 0.90).isValid, false);
    assert.strictEqual(assessDeclarationValueQuality('mrp', '95.00', 0.90).isValid, false);
  });

  await runTest('3. Valid net quantities (200 g, 1 kg, 1 L, 2 L) pass cleanly', () => {
    for (const q of ['200 g', '1 kg', '1 L', '2 L']) {
      const check = assessDeclarationValueQuality('netQuantity', q, 0.95);
      assert.strictEqual(check.isValid, true, `${q} should be valid`);
      assert.strictEqual(check.needsReview, false, `${q} should not need review at 0.95 conf`);
    }

    const extracted2L = extractNetQuantity('Net Quantity: 2 L');
    assert.strictEqual(extracted2L.value, '2 L');
    assert.strictEqual(extracted2L.confidence, 0.96);

    const comp2L = runComplianceCheck({
      extractedData: { ...FULL_COMPLIANT_BASE, netQuantity: { value: '2 L', confidence: 0.95 } },
      productCategory: 'FOOD_GROCERY',
    });
    assert.strictEqual(comp2L.checks.find((c) => c.dataKey === 'netQuantity').status, 'PASS');
  });

  await runTest('4. Malformed quantities fail and lot-code "Sa A2 06:18 L-533" does not false-extract "2 L"', () => {
    assert.strictEqual(assessDeclarationValueQuality('netQuantity', '0 g', 0.90).isValid, false);
    assert.strictEqual(assessDeclarationValueQuality('netQuantity', 'xyz', 0.90).isValid, false);

    const lotLine = extractNetQuantity('Pkd: 23/08/26\nSa A2 06:18 L-533');
    assert.strictEqual(lotLine.value, null);
  });

  await runTest('5. Valid dates pass and malformed/out-of-range calendar dates are rejected', () => {
    for (const d of ['23/08/26', '09/2026', 'SEP26', 'NOV27']) {
      assert.strictEqual(assessDeclarationValueQuality('manufactureDate', d, 0.90).isValid, true, `${d} valid`);
    }
    assert.strictEqual(assessDeclarationValueQuality('manufactureDate', '13/2026', 0.90).isValid, false);
    assert.strictEqual(assessDeclarationValueQuality('expiryDate', '99/99', 0.90).isValid, false);
    assert.strictEqual(assessDeclarationValueQuality('expiryDate', 'not-a-date', 0.90).isValid, false);
  });

  await runTest('6. Manual correction of previously flagged MRP "₹4" becomes PASS', () => {
    const corrected = runComplianceCheck({
      extractedData: {
        ...FULL_COMPLIANT_BASE,
        mrp: { value: '₹55.00 (Inclusive of all taxes)', confidence: 0.85, manualVerificationRequired: false },
      },
      productCategory: 'FOOD_GROCERY',
    });
    assert.strictEqual(corrected.checks.find((c) => c.dataKey === 'mrp').status, 'PASS');
    assert.strictEqual(corrected.overallStatus, 'COMPLIANT');
  });

  await runTest('7. Existing productName and brand ("Lhe") review behaviour remains intact', () => {
    const parsed = extractProductNameAndBrand('Lhe 2S Jam Fresh, Golden Yellow Turmeric Powder Irie PR aes');
    assert.strictEqual(parsed.productName.manualVerificationRequired, true);
    assert.strictEqual(parsed.brand.value, 'Lhe');
    assert.strictEqual(parsed.brand.manualVerificationRequired, true);
  });

  console.log(`Phase 7B.3.4.15 Results: ${passed}/${passed + failed} Passed`);
  return { passed, failed };
}

if (process.argv[1] && process.argv[1].endsWith('phase7b3_4_15.test.js')) {
  runPhase7B3_4_15Tests().then(({ failed }) => {
    process.exit(failed > 0 ? 1 : 0);
  });
}
