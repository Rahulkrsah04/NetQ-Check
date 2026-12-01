// ============================================================
// NetQ Check — Phase 7B.3.1 Safe OCR Early Stopping & Retry Tests
// Verifies exact worker.recognize() pass counts, early stopping
// safety guards, rotation early exit, and ScanProduct retry fix.
// ============================================================

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import {
  ocrService,
  evaluateEarlyStopEligibility,
  shouldExitRotationEarly,
  mergePassExtractions,
} from '../ocrService.js';
import { parseRealImageDeclarations } from '../ocr/realOcrParser.js';
import { shouldRunSharpenRetry } from '../imageProcessing/imagePreprocessor.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const projectRoot = path.resolve(__dirname, '../../../');

const FULL_COMPLIANT_LABEL_TEXT = [
  'ABC Premium Basmati Rice',
  'Net Wt: 1 kg',
  'MRP: Rs. 120.00 (Incl. of all taxes)',
  'Mfd. by: ABC Foods Pvt. Ltd., Plot 14, Industrial Area, Bhopal, MP - 462001',
  'Mfg Date: 06/2026',
  'Best Before: 05/2028',
  'Consumer Care: 1800-123-4567 | care@abcfoods.com',
  'Country of Origin: India',
].join('\n');

function createMockHarness(responseByPassKey) {
  const calls = [];
  let blobSeq = 0;

  const mockGenerateVariants = async (_imageFile, { rotationDegrees = 0, variants = [] } = {}) => {
    const out = {};
    for (const v of variants) {
      out[v] = `data:image/png;base64,MOCK_${v}_${rotationDegrees}_${++blobSeq}`;
    }
    return {
      isGenerated: true,
      variants: out,
      dimensions: { width: 2048, height: 1536 },
      appliedRotation: rotationDegrees,
    };
  };

  const mockWorker = {
    recognize: async (imageUrl) => {
      // imageUrl format: data:image/png;base64,MOCK_<variant>_<deg>_<seq>
      const match = String(imageUrl).match(/MOCK_([a-zA-Z]+)_(\d+)_/);
      const variant = match ? match[1] : 'unknown';
      const deg = match ? Number(match[2]) : 0;
      const key = `${variant}@${deg}`;
      calls.push(key);

      const payload = responseByPassKey[key] || responseByPassKey[variant] || { text: '', confidence: 0 };
      return {
        data: {
          text: payload.text || '',
          confidence: payload.confidence ?? 85,
          lines: payload.lines || [],
        },
      };
    },
  };

  return { calls, mockGenerateVariants, mockWorker };
}

export async function runPhase7B3_1Tests() {
  console.log('\n============================================================');
  console.log(' NetQ Check — Phase 7B.3.1 OCR Early Stopping & Retry Suite');
  console.log('============================================================\n');

  let passed = 0;
  let failed = 0;

  function test(name, fn) {
    try {
      fn();
      console.log(`  ✓ PASS: ${name}`);
      passed++;
    } catch (err) {
      console.error(`  ✗ FAIL: ${name}`);
      console.error(`    ${err.message}`);
      failed++;
    }
  }

  async function asyncTest(name, fn) {
    try {
      await fn();
      console.log(`  ✓ PASS: ${name}`);
      passed++;
    } catch (err) {
      console.error(`  ✗ FAIL: ${name}`);
      console.error(`    ${err.message}`);
      failed++;
    }
  }

  // ------------------------------------------------------------
  // [1] Conservative Early Stopping Scenarios
  // ------------------------------------------------------------
  console.log('[1] Testing Conservative OCR Early Stopping & Fallback Guards');

  await asyncTest('1. All 6 critical declarations present with high confidence -> stops after 1 pass (sharpenedColor)', async () => {
    const { calls, mockGenerateVariants, mockWorker } = createMockHarness({
      'sharpenedColor@0': { text: FULL_COMPLIANT_LABEL_TEXT, confidence: 92 },
      'localContrastMax@0': { text: FULL_COMPLIANT_LABEL_TEXT, confidence: 90 },
    });

    const res = await ocrService.extractText('data:image/png;base64,DUMMY', false, {
      _forceLoadable: true,
      _worker: mockWorker,
      _generateVariants: mockGenerateVariants,
    });

    assert.strictEqual(calls.length, 1, `Expected 1 worker.recognize() call, got ${calls.length}: ${calls.join(', ')}`);
    assert.deepStrictEqual(calls, ['sharpenedColor@0']);
    assert.strictEqual(res.earlyStopped, true);
    assert.strictEqual(res.passesExecuted, 1);
    assert.strictEqual(res.isSharpened, true);

    // Parity check against direct parser output
    const direct = parseRealImageDeclarations(FULL_COMPLIANT_LABEL_TEXT);
    assert.strictEqual(res.extractedData.mrp.value, direct.mrp.value);
    assert.strictEqual(res.extractedData.netQuantity.value, direct.netQuantity.value);
    assert.strictEqual(res.extractedData.manufacturer.value, direct.manufacturer.value);
    assert.strictEqual(res.extractedData.consumerCare.value, direct.consumerCare.value);
  });

  await asyncTest('2. One critical declaration missing -> does NOT early stop, runs fallback passes', async () => {
    const textMissingMrp = FULL_COMPLIANT_LABEL_TEXT.replace('MRP: Rs. 120.00 (Incl. of all taxes)', '');
    const { calls, mockGenerateVariants, mockWorker } = createMockHarness({
      'sharpenedColor@0': { text: textMissingMrp, confidence: 90 },
      'localContrastMax@0': { text: textMissingMrp, confidence: 88 },
      'localContrastInv@0': { text: FULL_COMPLIANT_LABEL_TEXT, confidence: 89 },
    });

    const res = await ocrService.extractText('data:image/png;base64,DUMMY', false, {
      _forceLoadable: true,
      _worker: mockWorker,
      _generateVariants: mockGenerateVariants,
    });

    assert.strictEqual(calls.length, 3, `Expected 3 passes, got ${calls.length}: ${calls.join(', ')}`);
    assert.deepStrictEqual(calls, ['sharpenedColor@0', 'localContrastMax@0', 'localContrastInv@0']);
    assert.strictEqual(res.earlyStopped, false);
    assert.strictEqual(res.extractedData.mrp.value, '₹120.00');
  });

  test('3. One critical declaration with low confidence (< 0.80) -> early stop blocked', () => {
    const parsed = parseRealImageDeclarations(FULL_COMPLIANT_LABEL_TEXT);
    parsed.consumerCare = { ...parsed.consumerCare, confidence: 0.70 };
    const gate = evaluateEarlyStopEligibility(parsed, { score: 150, wordCount: 25 });
    assert.strictEqual(gate.canStop, false);
    assert(gate.reason.includes('low_confidence_consumerCare'), `Unexpected reason: ${gate.reason}`);
  });

  test('4. Field with NEEDS_REVIEW status -> early stop blocked', () => {
    const parsed = parseRealImageDeclarations(FULL_COMPLIANT_LABEL_TEXT);
    parsed.mrp = { ...parsed.mrp, status: 'NEEDS_REVIEW', confidence: 0.90 };
    const gate = evaluateEarlyStopEligibility(parsed, { score: 150, wordCount: 25 });
    assert.strictEqual(gate.canStop, false);
    assert(gate.reason.includes('NEEDS_REVIEW'), `Unexpected reason: ${gate.reason}`);
  });

  test('5. Conflicting declaration candidates across passes -> early stop blocked', () => {
    const pass1 = parseRealImageDeclarations(FULL_COMPLIANT_LABEL_TEXT);
    const pass2 = parseRealImageDeclarations(FULL_COMPLIANT_LABEL_TEXT.replace('Rs. 120.00', 'Rs. 125.00'));
    const merged = mergePassExtractions([
      { passName: 'sharpenedColor', extractedData: pass1 },
      { passName: 'localContrastMax', extractedData: pass2 },
    ]);
    const gate = evaluateEarlyStopEligibility(merged, { score: 150, wordCount: 25 }, [
      { passName: 'sharpenedColor', extractedData: pass1 },
      { passName: 'localContrastMax', extractedData: pass2 },
    ]);
    assert.strictEqual(gate.canStop, false);
    assert.strictEqual(gate.reason, 'conflicting_mrp');
  });

  await asyncTest('6. Dark text on colored packaging -> recovered via localContrastMax', async () => {
    const partialPrimary = 'ABC Premium Basmati Rice\nNet Wt: 1 kg\nCountry of Origin: India';
    const maxRecovered = 'ABC Premium Basmati Rice\nNet Wt: 1 kg\nMRP: Rs. 120.00 (Incl. of all taxes)\nMfd. by: ABC Foods Pvt. Ltd., Bhopal - 462001\nMfg Date: 06/2026\nConsumer Care: 1800-123-4567';

    const { calls, mockGenerateVariants, mockWorker } = createMockHarness({
      'sharpenedColor@0': { text: partialPrimary, confidence: 78 },
      'localContrastMax@0': { text: maxRecovered, confidence: 91 },
      'localContrastInv@0': { text: '', confidence: 30 },
    });

    const res = await ocrService.extractText('data:image/png;base64,DUMMY', false, {
      _forceLoadable: true,
      _worker: mockWorker,
      _generateVariants: mockGenerateVariants,
    });

    assert(calls.includes('localContrastMax@0'), 'localContrastMax must execute when primary misses dark-on-color text');
    assert.strictEqual(res.earlyStopped, false);
    assert.strictEqual(res.extractedData.mrp.value, '₹120.00');
    assert(res.extractedData.manufacturer.value.includes('ABC Foods'));
  });

  await asyncTest('7. White text on dark packaging -> recovered via localContrastInv', async () => {
    const primaryText = 'SunPure Refined Oil\nNet Qty: 1 L\nMRP: Rs. 185.00';
    const invRecovered = 'SunPure Refined Oil\nNet Qty: 1 L\nMRP: Rs. 185.00\nMfd. by: SunPure Agro Ltd., Rajkot - 360001\nMfg Date: 07/2026\nConsumer Care: 1800-222-3344';

    const { calls, mockGenerateVariants, mockWorker } = createMockHarness({
      'sharpenedColor@0': { text: primaryText, confidence: 82 },
      'localContrastMax@0': { text: primaryText, confidence: 80 },
      'localContrastInv@0': { text: invRecovered, confidence: 90 },
    });

    const res = await ocrService.extractText('data:image/png;base64,DUMMY', false, {
      _forceLoadable: true,
      _worker: mockWorker,
      _generateVariants: mockGenerateVariants,
    });

    assert.deepStrictEqual(calls, ['sharpenedColor@0', 'localContrastMax@0', 'localContrastInv@0']);
    assert.strictEqual(res.extractedData.consumerCare.value, '1800-222-3344');
    assert(res.extractedData.manufacturer.value.includes('SunPure Agro'));
  });

  // ------------------------------------------------------------
  // [2] Rotation Early Exit Scenarios
  // ------------------------------------------------------------
  console.log('\n[2] Testing Rotation Fallback & Early Exit');

  await asyncTest('8. Strong rotated recognition at 90 deg -> exits rotation loop early (skips 270 & 180)', async () => {
    const { calls, mockGenerateVariants, mockWorker } = createMockHarness({
      'sharpenedColor@0': { text: 'x z q', confidence: 20 },
      'sharpenedColor@90': { text: FULL_COMPLIANT_LABEL_TEXT, confidence: 93 },
      'sharpenedColor@270': { text: 'should not run', confidence: 10 },
      'sharpenedColor@180': { text: 'should not run', confidence: 10 },
    });

    const res = await ocrService.extractText('data:image/png;base64,DUMMY', false, {
      _forceLoadable: true,
      _worker: mockWorker,
      _generateVariants: mockGenerateVariants,
    });

    assert.deepStrictEqual(calls, ['sharpenedColor@0', 'sharpenedColor@90']);
    assert.strictEqual(res.appliedRotation, 90);
    assert.strictEqual(res.earlyStopped, true);
    assert.strictEqual(res.extractedData.mrp.value, '₹120.00');
  });

  await asyncTest('9. Weak rotated recognition -> checks full [90, 270, 180] sequence and selects best angle', async () => {
    const weakText90 = 'rice salt oil pack'; // readable >= 4 words, < 4 critical declarations -> should NOT exit early
    const betterText180 = 'ABC Premium Rice\nNet Wt: 1 kg\nMRP: Rs. 120.00\nIndia';

    const { calls, mockGenerateVariants, mockWorker } = createMockHarness({
      'sharpenedColor@0': { text: 'qx', confidence: 15 },
      'sharpenedColor@90': { text: weakText90, confidence: 75 },
      'sharpenedColor@270': { text: 'zz yy', confidence: 25 },
      'sharpenedColor@180': { text: betterText180, confidence: 88 },
      'localContrastMax@180': { text: FULL_COMPLIANT_LABEL_TEXT, confidence: 90 },
      'localContrastInv@180': { text: FULL_COMPLIANT_LABEL_TEXT, confidence: 89 },
    });

    const res = await ocrService.extractText('data:image/png;base64,DUMMY', false, {
      _forceLoadable: true,
      _worker: mockWorker,
      _generateVariants: mockGenerateVariants,
    });

    assert.strictEqual(calls[0], 'sharpenedColor@0');
    assert.strictEqual(calls[1], 'sharpenedColor@90');
    assert.strictEqual(calls[2], 'sharpenedColor@270');
    assert.strictEqual(calls[3], 'sharpenedColor@180');
    assert.strictEqual(res.appliedRotation, 180);
    assert.strictEqual(shouldExitRotationEarly({ score: 60, wordCount: 4 }, {}), false);
  });

  await asyncTest('9b. 90 deg result with 4/6 declarations (2 missing) does NOT exit early -> checks 270 & 180', async () => {
    const partial90 = [
      'ABC Premium Basmati Rice',
      'Net Wt: 1 kg',
      'MRP: Rs. 120.00 (Incl. of all taxes)',
      'Mfg Date: 06/2026',
    ].join('\n'); // 4/6 critical fields, missing manufacturer & consumerCare

    const { calls, mockGenerateVariants, mockWorker } = createMockHarness({
      'sharpenedColor@0': { text: 'qx', confidence: 15 },
      'sharpenedColor@90': { text: partial90, confidence: 92 },
      'sharpenedColor@270': { text: 'zz', confidence: 20 },
      'sharpenedColor@180': { text: FULL_COMPLIANT_LABEL_TEXT, confidence: 93 },
    });

    const res = await ocrService.extractText('data:image/png;base64,DUMMY', false, {
      _forceLoadable: true,
      _worker: mockWorker,
      _generateVariants: mockGenerateVariants,
    });

    assert.deepStrictEqual(calls, ['sharpenedColor@0', 'sharpenedColor@90', 'sharpenedColor@270', 'sharpenedColor@180']);
    assert.strictEqual(res.appliedRotation, 180);
    assert.strictEqual(res.earlyStopped, true);
    assert(res.extractedData.manufacturer.value.includes('ABC Foods'));
  });

  test('9c. 90 deg result with 5/6 declarations + 1 NEEDS_REVIEW or ambiguous field must NOT exit early', () => {
    const parsed = parseRealImageDeclarations(FULL_COMPLIANT_LABEL_TEXT);
    const withNeedsReview = {
      ...parsed,
      mrp: { ...parsed.mrp, status: 'NEEDS_REVIEW', confidence: 0.90 },
    };
    assert.strictEqual(shouldExitRotationEarly({ score: 150, wordCount: 25 }, withNeedsReview), false);

    const withAmbiguous = {
      ...parsed,
      mrp: { ...parsed.mrp, isAmbiguous: true, confidence: 0.90 },
    };
    assert.strictEqual(shouldExitRotationEarly({ score: 150, wordCount: 25 }, withAmbiguous), false);
    assert.strictEqual(shouldExitRotationEarly({ score: 150, wordCount: 25 }, parsed), true);
  });

  // ------------------------------------------------------------
  // [3] ScanProduct Retry Bug Fix (preprocessedInfo removal)
  // ------------------------------------------------------------
  console.log('\n[3] Testing ScanProduct BUG-02 Retry Decision Fix');

  test('ScanProduct.jsx no longer references undeclared preprocessedInfo and preserves finally Blob cleanup', () => {
    const scanProductSrc = fs.readFileSync(path.join(projectRoot, 'src/pages/ScanProduct.jsx'), 'utf8');
    assert(!scanProductSrc.includes('preprocessedInfo'), 'ScanProduct.jsx must not reference undeclared preprocessedInfo');
    assert(scanProductSrc.includes('shouldRunSharpenRetry'), 'ScanProduct.jsx uses shouldRunSharpenRetry helper');
    assert(
      scanProductSrc.includes('finally') && scanProductSrc.includes('revokeTrackedBlobUrl(sharpenedPrep.processedImage)'),
      'ScanProduct.jsx revokes temporary retry Blob URL in finally block'
    );
  });

  test('10. Retry decision with blurry image (unsharpened & already-sharpened with missing fields)', () => {
    const fullData = parseRealImageDeclarations(FULL_COMPLIANT_LABEL_TEXT);
    const missingData = {
      ...fullData,
      manufacturer: { value: null, confidence: 0, status: 'NOT_DETECTED' },
    };

    // Unsharpened blurry image -> retry allowed
    assert.strictEqual(
      shouldRunSharpenRetry({ ocrResult: { success: true, isSharpened: false, extractedData: fullData }, isBlurry: true, isDemoPreset: false }),
      true
    );

    // Already sharpened + earlyStopped: false + blurry + missing critical -> alternative retry allowed
    assert.strictEqual(
      shouldRunSharpenRetry({ ocrResult: { success: true, isSharpened: true, earlyStopped: false, extractedData: missingData }, isBlurry: true, isDemoPreset: false }),
      true
    );

    // Already sharpened + crisp + high confidence + only missing declarations -> retry NOT allowed
    assert.strictEqual(
      shouldRunSharpenRetry({ ocrResult: { success: true, isSharpened: true, earlyStopped: false, extractedData: missingData }, isBlurry: false, isDemoPreset: false }),
      false
    );

    // earlyStopped: true -> retry NEVER allowed even if blurry or missing flags passed
    assert.strictEqual(
      shouldRunSharpenRetry({ ocrResult: { success: true, isSharpened: true, earlyStopped: true, extractedData: missingData }, isBlurry: true, isDemoPreset: false }),
      false
    );
  });

  test('11. Retry decision with low-confidence productName (< 0.65) -> allowed for unsharpened & sharpened-with-missing', () => {
    const fullData = parseRealImageDeclarations(FULL_COMPLIANT_LABEL_TEXT);
    const lowConfUnsharpened = {
      success: true,
      isSharpened: false,
      extractedData: { ...fullData, productName: { value: 'Unknown', confidence: 0.55 } },
    };
    assert.strictEqual(shouldRunSharpenRetry({ ocrResult: lowConfUnsharpened, isBlurry: false, isDemoPreset: false }), true);

    const lowConfSharpenedMissing = {
      success: true,
      isSharpened: true,
      earlyStopped: false,
      extractedData: {
        ...fullData,
        productName: { value: 'Unknown', confidence: 0.55 },
        mrp: { value: null, confidence: 0, status: 'NOT_DETECTED' },
      },
    };
    assert.strictEqual(shouldRunSharpenRetry({ ocrResult: lowConfSharpenedMissing, isBlurry: false, isDemoPreset: false }), true);
  });

  test('12. Retry decision with missing critical declarations -> returns true without throwing', () => {
    const unsharpenedMissing = {
      success: true,
      extractedData: {
        productName: { value: 'Sample Rice', confidence: 0.90 },
        mrp: { value: null, confidence: 0 },
        netQuantity: { value: '1 kg', confidence: 0.95 },
        manufacturer: { value: null, confidence: 0 },
      },
    };
    assert.strictEqual(shouldRunSharpenRetry({ ocrResult: unsharpenedMissing, isBlurry: false, isDemoPreset: false }), true);
    assert.strictEqual(shouldRunSharpenRetry({ ocrResult: unsharpenedMissing, isBlurry: false, isDemoPreset: true }), false);
  });

  // ------------------------------------------------------------
  // Summary
  // ------------------------------------------------------------
  console.log('\n============================================================');
  console.log(` Phase 7B.3.1 Test Results: ${passed} Passed, ${failed} Failed`);
  console.log('============================================================\n');

  if (failed > 0) {
    throw new Error(`Phase 7B.3.1 test suite failed with ${failed} failure(s)`);
  }

  return { passed, failed };
}

if (process.argv[1] && process.argv[1].endsWith('phase7b3_1.test.js')) {
  runPhase7B3_1Tests().catch((err) => {
    console.error(err);
    process.exit(1);
  });
}
