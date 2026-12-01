// ============================================================
// NetQ Check — Phase 7B.3.2 Lazy Variant Generation & Session Reuse Tests
// Verifies single-decode variant sessions, orientation buffer caching,
// lazy localContrastInv generation, exception-safe disposal, and parity.
// ============================================================

import assert from 'assert';
import {
  createOcrVariantSession,
  generateOcrVariants,
  shouldRunSharpenRetry,
  evaluateOcrSharpenRetry,
} from '../imageProcessing/imagePreprocessor.js';
import { ocrService } from '../ocrService.js';
import { parseRealImageDeclarations } from '../ocr/realOcrParser.js';
import { fuseMultiImageScan } from '../inspection/dataFusionService.js';

const FULL_LABEL = [
  'ABC Premium Basmati Rice',
  'Net Wt: 1 kg',
  'MRP: Rs. 120.00 (Incl. of all taxes)',
  'Mfd. by: ABC Foods Pvt. Ltd., Plot 14, Industrial Area, Bhopal, MP - 462001',
  'Mfg Date: 06/2026',
  'Best Before: 05/2028',
  'Consumer Care: 1800-123-4567 | care@abcfoods.com',
  'Country of Origin: India',
].join('\n');

function makeSyntheticImageData(width = 16, height = 16, seed = 10) {
  const data = new Uint8ClampedArray(width * height * 4);
  for (let i = 0; i < width * height; i++) {
    const idx = i * 4;
    data[idx] = (i * 7 + seed) % 256;
    data[idx + 1] = (i * 11 + seed) % 256;
    data[idx + 2] = (i * 13 + seed) % 256;
    data[idx + 3] = 255;
  }
  return { width, height, data };
}

function createSessionTestHooks(seed = 10) {
  let loaderCalls = 0;
  const renderedAngles = [];
  const encodedTags = [];

  const _loadImage = async (src) => {
    loaderCalls++;
    return { src, tag: `IMG_${seed}` };
  };

  const _renderBase = async (img, normDeg) => {
    renderedAngles.push(normDeg);
    return {
      width: 16,
      height: 16,
      originalDimensions: { width: 16, height: 16 },
      imageData: makeSyntheticImageData(16, 16, seed + normDeg),
    };
  };

  const _toBlob = async (w, h, data) => {
    const checksum = (data[0] || 0) + (data[4] || 0) + (data[8] || 0);
    const token = `data:image/png;base64,SYN_${w}x${h}_${checksum}_${encodedTags.length}`;
    encodedTags.push(token);
    return token;
  };

  return {
    hooks: { _loadImage, _renderBase, _toBlob },
    getLoaderCalls: () => loaderCalls,
    renderedAngles,
    encodedTags,
  };
}

export async function runPhase7B3_2Tests() {
  console.log('\n============================================================');
  console.log(' NetQ Check — Phase 7B.3.2 Variant Session & Lazy Fallback');
  console.log('============================================================\n');

  let passed = 0;
  let failed = 0;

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
  // [1] Session Lifecycle & Buffer Reuse
  // ------------------------------------------------------------
  console.log('[1] Testing Per-Image OCR Variant Session Lifecycle');

  await asyncTest('One original-image decode per session across repeated & rotated requests', async () => {
    const { hooks, getLoaderCalls, renderedAngles } = createSessionTestHooks(5);
    const session = createOcrVariantSession('data:image/png;base64,TEST', hooks);

    const r0 = await session.getVariants({ rotationDegrees: 0, variants: ['sharpenedColor'] });
    const r90 = await session.getVariants({ rotationDegrees: 90, variants: ['sharpenedColor'] });
    const r0Contrast = await session.getVariants({ rotationDegrees: 0, variants: ['localContrastMax'] });

    assert.strictEqual(r0.isGenerated, true);
    assert.strictEqual(r90.isGenerated, true);
    assert.strictEqual(r0Contrast.isGenerated, true);
    assert.strictEqual(getLoaderCalls(), 1, 'Source image decoded only once');
    assert.deepStrictEqual(renderedAngles, [0, 90], '0 deg sharpened buffer reused for localContrastMax without re-rendering');

    const stats = session.getStats();
    assert.strictEqual(stats.decodeCount, 1);
    assert.strictEqual(stats.sharpenCount, 2);
    assert.deepStrictEqual(stats.cachedOrientations, [0, 90]);

    session.dispose();
  });

  await asyncTest('Different rotation requests do not reuse an incorrect orientation buffer', async () => {
    const { hooks, renderedAngles } = createSessionTestHooks(20);
    const session = createOcrVariantSession('data:image/png;base64,TEST', hooks);

    const v0 = await session.getVariants({ rotationDegrees: 0, variants: ['sharpenedColor'] });
    const v270 = await session.getVariants({ rotationDegrees: 270, variants: ['sharpenedColor'] });

    assert.notStrictEqual(v0.variants.sharpenedColor, v270.variants.sharpenedColor);
    assert.deepStrictEqual(renderedAngles, [0, 270]);

    session.retainOnlyOrientation(270);
    assert.deepStrictEqual(session.getStats().cachedOrientations, [270]);
    session.dispose();
  });

  await asyncTest('dispose() releases references and is idempotent when called multiple times', async () => {
    const { hooks } = createSessionTestHooks(30);
    const session = createOcrVariantSession('data:image/png;base64,TEST', hooks);

    await session.getVariants({ rotationDegrees: 0, variants: ['sharpenedColor'] });
    assert.strictEqual(session.getStats().hasDecodedImage, true);

    session.dispose();
    session.dispose(); // second call must not throw

    const stats = session.getStats();
    assert.strictEqual(stats.disposed, true);
    assert.strictEqual(stats.hasDecodedImage, false);
    assert.deepStrictEqual(stats.cachedOrientations, []);

    const afterDispose = await session.getVariants({ rotationDegrees: 0, variants: ['sharpenedColor'] });
    assert.strictEqual(afterDispose.isGenerated, false);
  });

  await asyncTest('dispose() runs inside ocrService.extractText() even when worker.recognize() throws', async () => {
    let createdSession = null;
    const { hooks } = createSessionTestHooks(40);
    const throwingWorker = {
      recognize: async () => {
        throw new Error('Simulated Tesseract WASM crash');
      },
    };

    const res = await ocrService.extractText('data:image/png;base64,TEST', false, {
      _forceLoadable: true,
      _worker: throwingWorker,
      _createSession: (img) => {
        createdSession = createOcrVariantSession(img, hooks);
        return createdSession;
      },
    });

    assert.strictEqual(res.success, true);
    assert.ok(createdSession, 'Session was instantiated');
    assert.strictEqual(createdSession.getStats().disposed, true, 'Session disposed in finally despite recognition error');
  });

  // ------------------------------------------------------------
  // [2] Lazy Fallback Variant Generation in ocrService
  // ------------------------------------------------------------
  console.log('\n[2] Testing Lazy localContrastMax & localContrastInv Generation');

  await asyncTest('localContrastInv is NOT generated when localContrastMax resolves missing fields with score >= 90', async () => {
    let sessionRef = null;
    const { hooks, getLoaderCalls } = createSessionTestHooks(50);

    const partialFront = 'ABC Premium Basmati Rice\nNet Wt: 1 kg\nMRP: Rs. 120.00 (Incl. of all taxes)\nMfg Date: 06/2026\nConsumer Care: 1800-123-4567';
    const workerCalls = [];

    const mockWorker = {
      recognize: async () => {
        const idx = workerCalls.length;
        workerCalls.push(idx);
        if (idx === 0) {
          // primary sharpenedColor: high readability (>= 90), but missing manufacturer -> cannot early stop
          return { data: { text: partialFront, confidence: 91, lines: [] } };
        }
        // localContrastMax recovers manufacturer -> missingImportant is now false & score >= 90!
        return { data: { text: FULL_LABEL, confidence: 92, lines: [] } };
      },
    };

    const res = await ocrService.extractText('data:image/png;base64,TEST', false, {
      _forceLoadable: true,
      _worker: mockWorker,
      _createSession: (img) => {
        sessionRef = createOcrVariantSession(img, hooks);
        return sessionRef;
      },
    });

    const stats = sessionRef.getStats();
    assert.strictEqual(getLoaderCalls(), 1, 'Single image decode');
    assert.strictEqual(stats.sharpenCount, 1, 'Sharpened buffer computed once and reused');
    assert.deepStrictEqual(stats.generatedVariants, ['sharpenedColor@0', 'localContrastMax@0'], 'localContrastInv was NOT generated');
    assert.strictEqual(workerCalls.length, 2);
    assert.strictEqual(stats.disposed, true);
    assert(res.extractedData.manufacturer.value.includes('ABC Foods'));
  });

  await asyncTest('localContrastInv IS lazily generated when fallback condition requires it', async () => {
    let sessionRef = null;
    const { hooks, getLoaderCalls } = createSessionTestHooks(60);

    const primaryText = 'SunPure Refined Oil\nNet Qty: 1 L\nMRP: Rs. 185.00';
    const invText = `${primaryText}\nMfd. by: SunPure Agro Ltd., Rajkot - 360001\nMfg Date: 07/2026\nConsumer Care: 1800-222-3344`;
    const workerCalls = [];

    const mockWorker = {
      recognize: async () => {
        const idx = workerCalls.length;
        workerCalls.push(idx);
        if (idx < 2) return { data: { text: primaryText, confidence: 82, lines: [] } };
        return { data: { text: invText, confidence: 90, lines: [] } };
      },
    };

    const res = await ocrService.extractText('data:image/png;base64,TEST', false, {
      _forceLoadable: true,
      _worker: mockWorker,
      _createSession: (img) => {
        sessionRef = createOcrVariantSession(img, hooks);
        return sessionRef;
      },
    });

    const stats = sessionRef.getStats();
    assert.strictEqual(getLoaderCalls(), 1);
    assert.strictEqual(stats.sharpenCount, 1);
    assert.deepStrictEqual(stats.generatedVariants, [
      'sharpenedColor@0',
      'localContrastMax@0',
      'localContrastInv@0',
    ]);
    assert.strictEqual(res.extractedData.consumerCare.value, '1800-222-3344');
    assert.strictEqual(stats.disposed, true);
  });

  // ------------------------------------------------------------
  // [3] Compatibility & Accuracy Parity Across Scenarios
  // ------------------------------------------------------------
  console.log('\n[3] Testing Compatibility, Accuracy Parity & Multi-Image Isolation');

  await asyncTest('generateOcrVariants() remains backwards-compatible in headless environments', async () => {
    const res = await generateOcrVariants('sample.png');
    assert.strictEqual(res.isGenerated, false);
    assert.deepStrictEqual(res.variants, {});
  });

  await asyncTest('270 deg rotated label decodes once, reuses winning 270 buffer, and clears other rotations', async () => {
    let sessionRef = null;
    const { hooks, getLoaderCalls } = createSessionTestHooks(70);
    let callIdx = 0;

    const mockWorker = {
      recognize: async () => {
        callIdx++;
        if (callIdx === 1) return { data: { text: 'x', confidence: 10, lines: [] } }; // 0 deg
        if (callIdx === 2) return { data: { text: 'z', confidence: 12, lines: [] } }; // 90 deg
        if (callIdx === 3) {
          // 270 deg partial -> triggers localContrastMax@270 after 180 deg check
          return { data: { text: 'ABC Premium Basmati Rice\nNet Wt: 1 kg\nMRP: Rs. 120.00 (Incl. of all taxes)\nMfg Date: 06/2026\nConsumer Care: 1800-123-4567', confidence: 91, lines: [] } };
        }
        if (callIdx === 4) return { data: { text: 'qq', confidence: 10, lines: [] } }; // 180 deg weak
        return { data: { text: FULL_LABEL, confidence: 93, lines: [] } }; // localContrastMax@270
      },
    };

    const res = await ocrService.extractText('data:image/png;base64,TEST', false, {
      _forceLoadable: true,
      _worker: mockWorker,
      _createSession: (img) => {
        sessionRef = createOcrVariantSession(img, hooks);
        return sessionRef;
      },
    });

    const stats = sessionRef.getStats();
    assert.strictEqual(getLoaderCalls(), 1, 'Decoded once across 0, 90, 270, 180, and contrast pass');
    assert.strictEqual(stats.sharpenCount, 4, 'Only 0, 90, 270, 180 sharpened (no duplicate sharpen at 270 for contrast)');
    assert.deepStrictEqual(stats.generatedVariants, [
      'sharpenedColor@0',
      'sharpenedColor@90',
      'sharpenedColor@270',
      'sharpenedColor@180',
      'localContrastMax@270',
    ]);
    assert.strictEqual(res.appliedRotation, 270);
    assert.strictEqual(stats.disposed, true);
  });

  await asyncTest('Multi-image scan creates independent sessions with zero cross-image contamination', async () => {
    const sessions = [];
    const frontText = 'ABC Premium Basmati Rice\nNet Wt: 1 kg\nMRP: Rs. 120.00 (Incl. of all taxes)';
    const backText = 'Mfd. by: ABC Foods Pvt. Ltd., Bhopal - 462001\nMfg Date: 06/2026\nConsumer Care: 1800-123-4567';

    const runOne = async (text, seed) => {
      const { hooks } = createSessionTestHooks(seed);
      return ocrService.extractText(`data:image/png;base64,IMG_${seed}`, false, {
        _forceLoadable: true,
        _worker: { recognize: async () => ({ data: { text, confidence: 90, lines: [] } }) },
        _createSession: (img) => {
          const s = createOcrVariantSession(img, hooks);
          sessions.push(s);
          return s;
        },
      });
    };

    const frontRes = await runOne(frontText, 80);
    const backRes = await runOne(backText, 90);

    assert.strictEqual(sessions.length, 2);
    assert.notStrictEqual(sessions[0], sessions[1]);
    assert.strictEqual(sessions[0].getStats().disposed, true);
    assert.strictEqual(sessions[1].getStats().disposed, true);

    const fused = fuseMultiImageScan([
      { imageId: 'IMG-1', imageType: 'Front Label', extractedData: frontRes.extractedData },
      { imageId: 'IMG-2', imageType: 'Back Label', extractedData: backRes.extractedData },
    ]);
    assert.strictEqual(fused.unifiedData.mrp.value, '₹120.00');
    assert(fused.unifiedData.manufacturer.value.includes('ABC Foods'));
    assert.strictEqual(fused.hasConflicts, false);
  });

  await asyncTest('Blurry label retry & parity with evaluateOcrSharpenRetry remain intact', async () => {
    const weakText = 'ABC Premium Basmati Rice\nNet Wt: 1 kg';
    const strongText = FULL_LABEL;
    const r1 = { success: true, isSharpened: true, earlyStopped: false, rawText: weakText, extractedData: parseRealImageDeclarations(weakText) };
    assert.strictEqual(shouldRunSharpenRetry({ ocrResult: r1, isBlurry: true, isDemoPreset: false }), true);

    const r2 = { success: true, isSharpened: true, rawText: strongText, extractedData: parseRealImageDeclarations(strongText) };
    const merged = evaluateOcrSharpenRetry(r1, r2);
    assert.strictEqual(merged.sharpenRetryImproved, true);
    assert.strictEqual(merged.extractedData.mrp.value, '₹120.00');
  });

  // ------------------------------------------------------------
  // Summary
  // ------------------------------------------------------------
  console.log('\n============================================================');
  console.log(` Phase 7B.3.2 Test Results: ${passed} Passed, ${failed} Failed`);
  console.log('============================================================\n');

  if (failed > 0) {
    throw new Error(`Phase 7B.3.2 test suite failed with ${failed} failure(s)`);
  }

  return { passed, failed };
}

if (process.argv[1] && process.argv[1].endsWith('phase7b3_2.test.js')) {
  runPhase7B3_2Tests().catch((err) => {
    console.error(err);
    process.exit(1);
  });
}
