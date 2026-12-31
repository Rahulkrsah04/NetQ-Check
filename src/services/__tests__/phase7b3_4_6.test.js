// ============================================================
// NetQ Check — Phase 7B.3.4.6 Image Quality Feedback &
// Unreadable Declaration Handling Regression Suite
// ============================================================

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import {
  calculateCompositeQuality,
  collectImageQualityWarnings,
  evaluateUnreadableScanGuidance,
  buildImageQualityContext,
} from '../imageProcessing/imageQualityAnalyzer.js';
import { resolveDeclarationDisplayState } from '../inspection/dataFusionService.js';
import { runComplianceCheck } from '../complianceEngine.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const projectRoot = path.resolve(__dirname, '../../../');

const READABLE_COMPLETE_DATA = {
  productName: { value: 'NetQ Premium Basmati Rice', confidence: 0.94 },
  netQuantity: { value: '1 kg', confidence: 0.92 },
  mrp: { value: '₹145.00 (Inclusive of all taxes)', confidence: 0.95 },
  manufacturer: { value: 'ABC Foods Pvt. Ltd., Industrial Area, Pune - 411001', confidence: 0.90 },
  manufactureDate: { value: '06/2026', confidence: 0.89 },
  consumerCare: { value: 'Helpline: 1800-123-4567, email: care@abcfoods.com', confidence: 0.88 },
  unitSalePrice: { value: 'Rs. 145 per kg', confidence: 0.90 },
  batchNumber: { value: 'B.No. 2026-06', confidence: 0.92 },
  countryOfOrigin: { value: 'India', confidence: 0.92 },
};

export async function runPhase7B3_4_6Tests() {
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

  console.log('\n--- Running Phase 7B.3.4.6 Quality Feedback & Unreadable Declaration Tests ---');

  await runTest('1. calculateCompositeQuality preserves multiple warnings including blur and backward-compat primaryWarning', () => {
    const res = calculateCompositeQuality(
      { width: 450, height: 350 }, // Low resolution (<600px) -> warning #1
      { meanLuminance: 40, rmsContrast: 18, shadowRatio: 0.6, glareRatio: 0 }, // Underexposed + Very low contrast -> warnings #2, #3
      { laplacianVariance: 22, blurScore: 25 } // Potential text blur -> warning #4
    );

    assert.strictEqual(res.quality, 'POOR');
    assert(Array.isArray(res.warnings), 'warnings array should exist');
    assert(res.warnings.length >= 3, `expected >= 3 warnings, got ${res.warnings.length}`);
    assert(res.warnings.some(w => w.toLowerCase().includes('blur')), 'blur warning must be preserved in warnings array');
    assert.strictEqual(res.warning, res.warnings[0], 'quality.warning must remain primaryWarning');
    assert.strictEqual(res.primaryWarning, res.warnings[0], 'primaryWarning must match warnings[0]');
  });

  await runTest('2. collectImageQualityWarnings surfaces blur warning alongside earlier warnings without duplication', () => {
    const comp = calculateCompositeQuality(
      { width: 500, height: 400 },
      { meanLuminance: 42, rmsContrast: 24, shadowRatio: 0.5, glareRatio: 0 },
      { laplacianVariance: 20, blurScore: 22 }
    );

    const images = [
      { imageType: 'Front Label', quality: comp },
      { imageType: 'Front Label', quality: comp }, // duplicate image entry should not duplicate formatted warnings
    ];

    const collected = collectImageQualityWarnings(images);
    assert(collected.some(w => w.includes('underexposed')), 'exposure warning should be present');
    assert(collected.some(w => w.toLowerCase().includes('blur')), 'blur warning must remain visible when other warnings exist');
    assert.strictEqual(new Set(collected).size, collected.length, 'warnings should be deduplicated');
  });

  await runTest('3. Blurry/POOR image with missing critical fields produces post-OCR re-capture guidance', () => {
    const guidance = evaluateUnreadableScanGuidance({
      images: [
        {
          imageType: 'Back Label',
          qualityStatus: 'POOR',
          quality: {
            quality: 'POOR',
            flags: ['Potential text blur'],
            metrics: { blurScore: 28, pixelStats: { laplacianVariance: 24 } },
          },
        },
      ],
      unifiedData: {
        productName: { value: 'Basmati Rice', confidence: 0.85 },
        netQuantity: { value: null, confidence: 0 },
        mrp: { value: null, confidence: 0 },
        manufacturer: { value: null, confidence: 0 },
        manufactureDate: { value: null, confidence: 0 },
        consumerCare: { value: null, confidence: 0 },
      },
    });

    assert.strictEqual(guidance.shouldWarn, true);
    assert(guidance.affectedFields.includes('mrp'), 'missing mrp should be flagged');
    assert(guidance.affectedFields.includes('netQuantity'), 'missing netQuantity should be flagged');
    assert(guidance.message && guidance.message.toLowerCase().includes('clearer photograph'), 'guidance should suggest clearer photo or manual verification');
  });

  await runTest('4. Clear readable image does not receive unnecessary blur guidance (even if a field is missing)', () => {
    const clearMissingGuidance = evaluateUnreadableScanGuidance({
      images: [
        {
          imageType: 'Front Label',
          qualityStatus: 'GOOD',
          quality: {
            quality: 'GOOD',
            flags: ['Adequate image resolution', 'Sharp edge definition'],
            metrics: { blurScore: 90, pixelStats: { laplacianVariance: 210 } },
          },
        },
      ],
      unifiedData: {
        ...READABLE_COMPLETE_DATA,
        mrp: { value: null, confidence: 0 },
      },
    });
    assert.strictEqual(clearMissingGuidance.shouldWarn, false);
    assert.strictEqual(clearMissingGuidance.message, null);

    // Also: blurry image where sharpen retry succeeded and all critical fields are >= 0.75 confidence
    const blurryButReadableGuidance = evaluateUnreadableScanGuidance({
      images: [
        {
          imageType: 'Front Label',
          qualityStatus: 'ACCEPTABLE',
          quality: {
            quality: 'ACCEPTABLE',
            flags: ['Potential text blur'],
            metrics: { blurScore: 55, pixelStats: { laplacianVariance: 55 } },
          },
        },
      ],
      unifiedData: READABLE_COMPLETE_DATA,
    });
    assert.strictEqual(blurryButReadableGuidance.shouldWarn, false);
  });

  await runTest('5. Poor-quality unreadable mandatory declaration leads to NEEDS_REVIEW instead of NON_COMPLIANT', () => {
    const qualityContext = buildImageQualityContext([
      {
        imageType: 'Back Label',
        qualityStatus: 'POOR',
        quality: {
          quality: 'POOR',
          flags: ['Potential text blur'],
          metrics: { blurScore: 30, pixelStats: { laplacianVariance: 25 } },
        },
      },
    ]);
    assert.strictEqual(qualityContext.hasInsufficientQuality, true);

    const dataWithUnreadableMrp = {
      ...READABLE_COMPLETE_DATA,
      mrp: { value: null, confidence: 0 },
    };

    const result = runComplianceCheck({
      extractedData: dataWithUnreadableMrp,
      productCategory: 'GENERAL_PACKAGED',
      imageQualityContext: qualityContext,
    });

    assert.strictEqual(result.overallStatus, 'NEEDS_REVIEW', `expected NEEDS_REVIEW, got ${result.overallStatus}`);
    const mrpCheck = result.checks.find(c => c.dataKey === 'mrp');
    assert.strictEqual(mrpCheck.status, 'REVIEW');
    assert.strictEqual(mrpCheck.manualVerificationRequired, true);
    assert.strictEqual(mrpCheck.unreadableDueToQuality, true);
  });

  await runTest('6. Confirmed missing declaration on readable image (and invalid detected value on poor image) still produces NON_COMPLIANT', () => {
    const readableQualityContext = buildImageQualityContext([
      {
        imageType: 'Front Label',
        qualityStatus: 'GOOD',
        quality: {
          quality: 'GOOD',
          flags: ['Sharp edge definition'],
          metrics: { blurScore: 88, pixelStats: { laplacianVariance: 195 } },
        },
      },
    ]);
    assert.strictEqual(readableQualityContext.hasInsufficientQuality, false);

    const confirmedMissingRes = runComplianceCheck({
      extractedData: {
        ...READABLE_COMPLETE_DATA,
        mrp: { value: null, confidence: 0 },
      },
      productCategory: 'GENERAL_PACKAGED',
      imageQualityContext: readableQualityContext,
    });
    assert.strictEqual(confirmedMissingRes.overallStatus, 'NON_COMPLIANT');
    const mrpCheck = confirmedMissingRes.checks.find(c => c.dataKey === 'mrp');
    assert.strictEqual(mrpCheck.status, 'FAIL');

    // Invalid detected value on poor image must still FAIL (not masked as unreadable)
    const invalidDetectedOnPoor = runComplianceCheck({
      extractedData: {
        ...READABLE_COMPLETE_DATA,
        mrp: { value: 'invalid-price', confidence: 0.85 },
      },
      productCategory: 'GENERAL_PACKAGED',
      imageQualityContext: { hasInsufficientQuality: true, poorOrBlurryCount: 1 },
    });
    assert.strictEqual(invalidDetectedOnPoor.overallStatus, 'NON_COMPLIANT');
  });

  await runTest('7. Existing low-confidence (<0.75) REVIEW and manual-edit recovery remain intact', () => {
    const lowConfResult = runComplianceCheck({
      extractedData: {
        ...READABLE_COMPLETE_DATA,
        mrp: { value: '₹145.00', confidence: 0.62 },
      },
      productCategory: 'GENERAL_PACKAGED',
    });
    assert.strictEqual(lowConfResult.overallStatus, 'NEEDS_REVIEW');
    const lowConfMrp = lowConfResult.checks.find(c => c.dataKey === 'mrp');
    assert.strictEqual(lowConfMrp.status, 'REVIEW');
    assert.strictEqual(lowConfMrp.manualVerificationRequired, true);

    // Simulating manual user edit filling in a readable MRP on an otherwise poor-quality scan
    const manuallyVerifiedResult = runComplianceCheck({
      extractedData: {
        ...READABLE_COMPLETE_DATA,
        mrp: { value: '₹145.00 (Inclusive of all taxes)', confidence: 0.85, manualVerificationRequired: false },
      },
      productCategory: 'GENERAL_PACKAGED',
      imageQualityContext: { hasInsufficientQuality: true, poorOrBlurryCount: 1 },
    });
    assert.strictEqual(manuallyVerifiedResult.overallStatus, 'COMPLIANT');
  });

  await runTest('8. BUG-01: handleRunCompliance in ScanProduct.jsx uses labelImages instead of out-of-scope imagesToProcess', () => {
    const src = fs.readFileSync(path.join(projectRoot, 'src/pages/ScanProduct.jsx'), 'utf8');
    const fnStart = src.indexOf('const handleRunCompliance = async () => {');
    const fnEnd = src.indexOf('const activeFusedData =', fnStart);
    assert(fnStart !== -1 && fnEnd > fnStart, 'handleRunCompliance block should be found');
    const fnBody = src.slice(fnStart, fnEnd);

    assert(!fnBody.includes('imagesToProcess'), 'handleRunCompliance must not reference out-of-scope imagesToProcess');
    assert(fnBody.includes('buildImageQualityContext(labelImages)'), 'handleRunCompliance builds imageQualityContext from labelImages');
    assert(fnBody.includes('evaluateComplianceWithPython('), 'handleRunCompliance uses Python compliance evaluation');
    assert(fnBody.includes('imageQualityContext'), 'handleRunCompliance forwards imageQualityContext');
    assert(fnBody.includes('persistInspectionToSQLite('), 'handleRunCompliance persists inspection to SQLite');
    assert(fnBody.includes('images: labelImages'), 'handleRunCompliance passes labelImages to SQLite persistence');
    assert(fnBody.includes('labelImages: persistedImages'), 'handleRunCompliance passes persisted labelImages to result route');
  });

  await runTest('9. BUG-02: resolveDeclarationDisplayState clears stale Needs Review on verified edit while preserving genuine review states', () => {
    const lowConfField = {
      value: '₹8',
      confidence: 0.65,
      manualVerificationRequired: true,
      remarks: 'Currency price detected without explicit "MRP" prefix — please verify printed MRP.',
    };

    // Unedited low-confidence field remains Needs Review
    const unedited = resolveDeclarationDisplayState(lowConfField, undefined);
    assert.strictEqual(unedited.needsManualReview, true);
    assert.strictEqual(unedited.conf, 0.65);

    // Manually verified edit (confidence 0.85, manualVerificationRequired: false) clears stale Needs Review
    const verifiedEdit = resolveDeclarationDisplayState(lowConfField, {
      value: '₹145.00 (Inclusive of all taxes)',
      confidence: 0.85,
      manualVerificationRequired: false,
    });
    assert.strictEqual(verifiedEdit.displayVal, '₹145.00 (Inclusive of all taxes)');
    assert.strictEqual(verifiedEdit.conf, 0.85);
    assert.strictEqual(verifiedEdit.manualVerificationRequired, false);
    assert.strictEqual(verifiedEdit.needsManualReview, false);
    assert.strictEqual(verifiedEdit.remarks, 'Manually verified');

    // Edit with 50–74% displayed confidence keeps Needs Review
    const uncertainEdit = resolveDeclarationDisplayState(lowConfField, {
      value: '₹145?',
      confidence: 0.60,
      manualVerificationRequired: false,
    });
    assert.strictEqual(uncertainEdit.needsManualReview, true);

    const flaggedEdit = resolveDeclarationDisplayState(lowConfField, {
      value: '₹145',
      confidence: 0.85,
      manualVerificationRequired: true,
    });
    // The underlying flag is retained, but an 85% OCR badge is Detected.
    assert.strictEqual(flaggedEdit.needsManualReview, false);
    assert.strictEqual(flaggedEdit.verificationStatus, 'DETECTED');
    assert.strictEqual(flaggedEdit.manualVerificationRequired, true);

    // NOT_DETECTED field remains NOT_DETECTED when unedited or cleared
    const notDetected = resolveDeclarationDisplayState({ value: null, confidence: 0 }, undefined);
    assert.strictEqual(notDetected.displayVal, '');
    assert.strictEqual(notDetected.conf, 0);
    assert.strictEqual(notDetected.needsManualReview, false);

    const clearedEdit = resolveDeclarationDisplayState(lowConfField, {
      value: '',
      confidence: 0,
      manualVerificationRequired: false,
    });
    assert.strictEqual(clearedEdit.displayVal, '');
    assert.strictEqual(clearedEdit.conf, 0);
    assert.strictEqual(clearedEdit.needsManualReview, false);
  });

  console.log(`Phase 7B.3.4.6 Results: ${passed}/${passed + failed} Passed`);
  return { passed, failed };
}

if (process.argv[1] && process.argv[1].endsWith('phase7b3_4_6.test.js')) {
  runPhase7B3_4_6Tests().then(({ failed }) => {
    process.exit(failed > 0 ? 1 : 0);
  });
}
