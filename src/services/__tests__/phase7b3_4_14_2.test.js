// ============================================================
// NetQ Check — Phase 7B.3.4.14.2 Manual Review Enforcement &
// Compliance Safety Regression Suite
// ============================================================

import assert from 'assert';
import { normalizeExtractedData } from '../normalization/dataNormalizer.js';
import { runComplianceCheck } from '../complianceEngine.js';
import { extractProductNameAndBrand } from '../ocr/realOcrParser.js';
import { formatPdfDeclarationValue } from '../reportService.js';

const BASE_VALID_DATA = {
  productName: { value: 'Everest Turmeric Powder', confidence: 0.92, manualVerificationRequired: false },
  netQuantity: { value: '200 g', confidence: 0.95 },
  mrp: { value: '₹100.00 (Inclusive of all taxes)', confidence: 0.95 },
  manufacturer: { value: 'Everest Food Products Pvt. Ltd., Mumbai 400089', confidence: 0.90 },
  manufactureDate: { value: '09/2026', confidence: 0.90 },
  consumerCare: { value: 'Helpline: 1800-123-4567, email: customercare@everestspices.com', confidence: 0.90 },
  unitSalePrice: { value: 'Rs. 500 per kg', confidence: 0.90 },
  batchNumber: { value: 'B.No. P090779219', confidence: 0.90 },
};

export async function runPhase7B3_4_14_2Tests() {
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

  console.log('\n--- Running Phase 7B.3.4.14.2 Manual Review Enforcement Tests ---');

  await runTest('1. Product name confidence 0.80 + manualVerificationRequired: true produces REVIEW & NEEDS_REVIEW', () => {
    const res = runComplianceCheck({
      extractedData: {
        ...BASE_VALID_DATA,
        productName: {
          value: 'Lhe 2S Jam Fresh, Golden Yellow Turmeric Powder Irie PR aes',
          confidence: 0.80,
          manualVerificationRequired: true,
        },
      },
      productCategory: 'FOOD_GROCERY',
    });

    const prodCheck = res.checks.find((c) => c.dataKey === 'productName');
    assert.strictEqual(prodCheck.status, 'REVIEW');
    assert.strictEqual(prodCheck.manualVerificationRequired, true);
    assert.strictEqual(res.overallStatus, 'NEEDS_REVIEW');
  });

  await runTest('2. Everest "Lhe" regression: derived brand inherits manualVerificationRequired: true and stays flagged', () => {
    const parsed = extractProductNameAndBrand('Lhe 2S Jam Fresh, Golden Yellow Turmeric Powder Irie PR aes');
    assert.strictEqual(parsed.productName.manualVerificationRequired, true);
    assert.strictEqual(parsed.brand.value, 'Lhe');
    assert.strictEqual(parsed.brand.confidence, 0.75);
    assert.strictEqual(parsed.brand.manualVerificationRequired, true);

    const norm = normalizeExtractedData({ brand: parsed.brand });
    assert.strictEqual(norm.brand.manualVerificationRequired, true);
  });

  await runTest('3. normalizeExtractedData preserves all five metadata fields', () => {
    const normalized = normalizeExtractedData({
      productName: {
        value: 'Test Product',
        confidence: 0.80,
        manualVerificationRequired: true,
        rejectedAsNoise: false,
        originalValue: 'Orig Test Product',
        sourceImageId: 'IMG-BENCH-002-F_90',
        sourceImageType: 'Front Label',
      },
      brand: {
        value: null,
        confidence: 0,
        manualVerificationRequired: true,
        rejectedAsNoise: true,
        originalValue: '_',
        sourceImageId: 'IMG-BENCH-001-B_90',
        sourceImageType: 'Back Label',
      },
    });

    assert.strictEqual(normalized.productName.manualVerificationRequired, true);
    assert.strictEqual(normalized.productName.rejectedAsNoise, false);
    assert.strictEqual(normalized.productName.originalValue, 'Orig Test Product');
    assert.strictEqual(normalized.productName.sourceImageId, 'IMG-BENCH-002-F_90');
    assert.strictEqual(normalized.productName.sourceImageType, 'Front Label');

    assert.strictEqual(normalized.brand.manualVerificationRequired, true);
    assert.strictEqual(normalized.brand.rejectedAsNoise, true);
    assert.strictEqual(normalized.brand.originalValue, '_');
    assert.strictEqual(normalized.brand.sourceImageId, 'IMG-BENCH-001-B_90');
    assert.strictEqual(normalized.brand.sourceImageType, 'Back Label');
  });

  await runTest('4. Rejected OCR noise (rejectedAsNoise: true, value: null) cannot become PASS', () => {
    const res = runComplianceCheck({
      extractedData: {
        ...BASE_VALID_DATA,
        productName: {
          value: null,
          confidence: 0,
          rejectedAsNoise: true,
          manualVerificationRequired: true,
          originalValue: '_ . a — oo Tea » GaN ies ARI X ASTI 3',
        },
      },
      productCategory: 'FOOD_GROCERY',
    });

    const prodCheck = res.checks.find((c) => c.dataKey === 'productName');
    assert.notStrictEqual(prodCheck.status, 'PASS');
    assert.strictEqual(prodCheck.status, 'FAIL');
    assert.strictEqual(res.overallStatus, 'NON_COMPLIANT');
  });

  await runTest('5. Manual correction with manualVerificationRequired: false can become PASS', () => {
    const res = runComplianceCheck({
      extractedData: {
        ...BASE_VALID_DATA,
        productName: {
          value: 'Everest Turmeric Powder',
          confidence: 0.85,
          manualVerificationRequired: false,
        },
      },
      productCategory: 'FOOD_GROCERY',
    });

    const prodCheck = res.checks.find((c) => c.dataKey === 'productName');
    assert.strictEqual(prodCheck.status, 'PASS');
    assert.strictEqual(res.overallStatus, 'COMPLIANT');
  });

  await runTest('6. Existing valid MRP, date, and quantity checks remain PASS', () => {
    const res = runComplianceCheck({
      extractedData: BASE_VALID_DATA,
      productCategory: 'FOOD_GROCERY',
    });

    assert.strictEqual(res.checks.find((c) => c.dataKey === 'mrp').status, 'PASS');
    assert.strictEqual(res.checks.find((c) => c.dataKey === 'netQuantity').status, 'PASS');
    assert.strictEqual(res.checks.find((c) => c.dataKey === 'manufactureDate').status, 'PASS');
    assert.strictEqual(res.overallStatus, 'COMPLIANT');
  });

  await runTest('7. PDF formatter distinguishes verified, manual review, rejected noise, and missing declarations', () => {
    assert.strictEqual(
      formatPdfDeclarationValue({ value: 'Everest Turmeric Powder', confidence: 0.92, manualVerificationRequired: false }),
      'Everest Turmeric Powder [Verified]'
    );
    assert.strictEqual(
      formatPdfDeclarationValue({ value: 'Lhe 2S Jam Fresh', confidence: 0.80, manualVerificationRequired: true }),
      'Lhe 2S Jam Fresh [Needs Manual Review]'
    );
    assert.strictEqual(
      formatPdfDeclarationValue({ value: null, confidence: 0, rejectedAsNoise: true }),
      'Not Detected (Rejected OCR Noise)'
    );
    assert.strictEqual(
      formatPdfDeclarationValue({ value: null, confidence: 0 }),
      'Missing / Not Detected'
    );
  });

  console.log(`Phase 7B.3.4.14.2 Results: ${passed}/${passed + failed} Passed`);
  return { passed, failed };
}

if (process.argv[1] && process.argv[1].endsWith('phase7b3_4_14_2.test.js')) {
  runPhase7B3_4_14_2Tests().then(({ failed }) => {
    process.exit(failed > 0 ? 1 : 0);
  });
}
