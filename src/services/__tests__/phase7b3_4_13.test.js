// ============================================================
// NetQ Check — Phase 7B.3.4.13 Adaptive Rotation Gate Hardening
// Deterministic unit & integration regression suite.
// ============================================================

import assert from 'assert';
import {
  ocrService,
  scoreOcrReadability,
  shouldAttemptRotationSearch,
  shouldExitRotationEarly,
} from '../ocrService.js';
import {
  createOcrVariantSession,
  evaluateOcrSharpenRetry,
  validateOcrInputDimensions,
} from '../imageProcessing/imagePreprocessor.js';

const FULL_UPRIGHT_LABEL = [
  'ABC Premium Basmati Rice',
  'Net Quantity: 1 kg',
  'MRP: Rs. 145.00 (Incl. of all taxes)',
  'Mfd. by: ABC Foods Pvt. Ltd., Industrial Area, Pune - 411001',
  'Mfg Date: 06/2026',
  'Best Before: 05/2028',
  'Consumer Care: 1800-123-4567 | care@abcfoods.com',
].join('\n');

function makeRotationSession(imageFile, visitedAngles) {
  let currentDeg = 0;
  return createOcrVariantSession(imageFile, {
    _loadImage: async () => ({ tag: 'MOCK_IMG' }),
    _renderBase: async (img, deg) => {
      currentDeg = deg;
      visitedAngles.push(deg);
      return {
        width: 100,
        height: 100,
        originalDimensions: { width: 100, height: 100 },
        imageData: { width: 100, height: 100, data: new Uint8ClampedArray(100 * 100 * 4) },
      };
    },
    _toBlob: async () => `MOCK_BUF_${currentDeg}`,
  });
}

export async function runPhase7B3_4_13Tests() {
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

  console.log('\n--- Running Phase 7B.3.4.13 Adaptive Rotation Gate Tests ---');

  await runTest('1. Dense sideways 0° text clearing wordCount>=5 & score>=45 still triggers rotation and selects 90°', async () => {
    const noisySideways = '_ . a — oo Tea » GaN ies ARI X ASTI 3 foo bar baz qux';
    const r0 = scoreOcrReadability(noisySideways, 75);
    assert(r0.wordCount >= 5 && r0.score >= 45, 'Precondition: 0° noise clears legacy gate');

    const visitedAngles = [];
    const res = await ocrService.extractText('data:image/png;base64,SIDEWAYS', false, {
      _forceLoadable: true,
      _createSession: (f) => makeRotationSession(f, visitedAngles),
      _worker: {
        recognize: async (buf) => {
          if (buf === 'MOCK_BUF_0') return { data: { text: noisySideways, confidence: 75, lines: [] } };
          if (buf === 'MOCK_BUF_90') return { data: { text: FULL_UPRIGHT_LABEL, confidence: 92, lines: [] } };
          return { data: { text: 'noise', confidence: 20, lines: [] } };
        },
        terminate: async () => {},
      },
    });

    assert.strictEqual(res.appliedRotation, 90);
    assert(visitedAngles.includes(90), '90° orientation was evaluated');
    assert.strictEqual(res.extractedData.mrp.value, '₹145.00');
  });

  await runTest('2. Upside-down 0° text clearing wordCount>=5 & score>=45 still triggers rotation and selects 180°', async () => {
    const noisyUpsideDown = 'vno uoy did ees snoitcurtsni dna sliated erom txet';
    const r0 = scoreOcrReadability(noisyUpsideDown, 80);
    assert(r0.wordCount >= 5 && r0.score >= 45, 'Precondition: 0° upside-down clears legacy gate');

    const visitedAngles = [];
    const res = await ocrService.extractText('data:image/png;base64,UPSIDE_DOWN', false, {
      _forceLoadable: true,
      _createSession: (f) => makeRotationSession(f, visitedAngles),
      _worker: {
        recognize: async (buf) => {
          if (buf === 'MOCK_BUF_0') return { data: { text: noisyUpsideDown, confidence: 80, lines: [] } };
          if (buf === 'MOCK_BUF_180') return { data: { text: FULL_UPRIGHT_LABEL, confidence: 93, lines: [] } };
          return { data: { text: 'aaa bbb', confidence: 25, lines: [] } };
        },
        terminate: async () => {},
      },
    });

    assert.strictEqual(res.appliedRotation, 180);
    assert(visitedAngles.includes(180), '180° orientation was evaluated');
    assert.strictEqual(res.extractedData.netQuantity.value, '1 kg');
  });

  await runTest('3. Correctly oriented readable label avoids unnecessary rotation (even when a statutory field is omitted)', async () => {
    const partialFrontLabel = 'ABC Premium Basmati Rice\nNet Quantity: 1 kg\nPacked in India';
    const r0 = scoreOcrReadability(partialFrontLabel, 88);
    assert.strictEqual(
      shouldAttemptRotationSearch(
        r0,
        {
          productName: { value: 'ABC Premium Basmati Rice', confidence: 0.85 },
          netQuantity: { value: '1 kg', confidence: 0.94 },
        },
        partialFrontLabel
      ),
      false,
      'Readable upright front label should skip rotation search'
    );

    const visitedAngles = [];
    const res = await ocrService.extractText('data:image/png;base64,UPRIGHT', false, {
      _forceLoadable: true,
      _createSession: (f) => makeRotationSession(f, visitedAngles),
      _worker: {
        recognize: async () => ({ data: { text: FULL_UPRIGHT_LABEL, confidence: 92, lines: [] } }),
        terminate: async () => {},
      },
    });

    assert.strictEqual(res.appliedRotation, 0);
    assert.deepStrictEqual(visitedAngles, [0]);
  });

  await runTest('4. Low-quality / insufficient-evidence 0° output triggers rotation search', () => {
    assert.strictEqual(
      shouldAttemptRotationSearch({ score: 20, wordCount: 2, keywordCount: 0 }, {}, 'ab cd'),
      true
    );
    assert.strictEqual(
      shouldAttemptRotationSearch(
        { score: 52, wordCount: 5, keywordCount: 0 },
        { mrp: { value: '₹23', confidence: 0.65 } },
        '_ . a — oo Tea » GaN ies ARI X ASTI 3'
      ),
      true
    );
  });

  await runTest('5. Early exit stops after a genuinely successful alternative orientation (90° skips 270° & 180°)', async () => {
    const visitedAngles = [];
    const res = await ocrService.extractText('data:image/png;base64,EARLY90', false, {
      _forceLoadable: true,
      _createSession: (f) => makeRotationSession(f, visitedAngles),
      _worker: {
        recognize: async (buf) => {
          if (buf === 'MOCK_BUF_0') return { data: { text: 'garbled 0', confidence: 20, lines: [] } };
          if (buf === 'MOCK_BUF_90') return { data: { text: FULL_UPRIGHT_LABEL, confidence: 94, lines: [] } };
          return { data: { text: 'should not run', confidence: 10, lines: [] } };
        },
        terminate: async () => {},
      },
    });

    assert.strictEqual(res.appliedRotation, 90);
    assert.deepStrictEqual(visitedAngles, [0, 90]);
    assert.strictEqual(shouldExitRotationEarly({ score: 150, wordCount: 25 }, res.extractedData), true);
  });

  await runTest('6. appliedRotation accurately reports 270° when 270° wins', async () => {
    const visitedAngles = [];
    const res = await ocrService.extractText('data:image/png;base64,ROT270', false, {
      _forceLoadable: true,
      _createSession: (f) => makeRotationSession(f, visitedAngles),
      _worker: {
        recognize: async (buf) => {
          if (buf === 'MOCK_BUF_270') return { data: { text: FULL_UPRIGHT_LABEL, confidence: 93, lines: [] } };
          return { data: { text: 'noise tokens only', confidence: 30, lines: [] } };
        },
        terminate: async () => {},
      },
    });

    assert.strictEqual(res.appliedRotation, 270);
  });

  await runTest('7. Existing sharpen-retry merge and AbortSignal cancellation remain intact', async () => {
    const orig = {
      success: true,
      appliedRotation: 90,
      rawText: 'orig',
      extractedData: { mrp: { value: null, confidence: 0 } },
    };
    const retry = {
      success: true,
      appliedRotation: 0,
      rawText: 'MRP: Rs. 95.00',
      extractedData: { mrp: { value: '₹95.00', confidence: 0.9 } },
    };
    const merged = evaluateOcrSharpenRetry(orig, retry);
    assert.strictEqual(merged.appliedRotation, 90);
    assert.strictEqual(merged.extractedData.mrp.value, '₹95.00');

    const controller = new AbortController();
    controller.abort();
    let aborted = false;
    try {
      await ocrService.extractText('data:image/png;base64,ABORT', false, {
        _forceLoadable: true,
        signal: controller.signal,
      });
    } catch (err) {
      aborted = err?.name === 'AbortError';
    }
    assert.strictEqual(aborted, true);
  });

  await runTest('8. Tiny 2x36 strip is rejected before OCR execution while valid dimensions pass', async () => {
    const tiny = validateOcrInputDimensions(2, 36);
    assert.strictEqual(tiny.valid, false);
    const valid = validateOcrInputDimensions(1350, 1800);
    assert.strictEqual(valid.valid, true);

    let recognizeCalled = false;
    const res = await ocrService.extractText('data:image/png;base64,TINY2X36', false, {
      _forceLoadable: true,
      _createSession: () => ({
        async getVariants() {
          return {
            isGenerated: true,
            variants: { sharpenedColor: 'MOCK_TINY_2X36' },
            dimensions: { width: 2, height: 36 },
            originalDimensions: { width: 2, height: 36 },
            appliedRotation: 0,
          };
        },
        dispose() {},
      }),
      _worker: {
        recognize: async () => {
          recognizeCalled = true;
          return { data: { text: '', confidence: 0, lines: [] } };
        },
        terminate: async () => {},
      },
    });

    assert.strictEqual(recognizeCalled, false, 'Must skip worker.recognize() on 2x36 input');
    assert.strictEqual(res.extractedData.productName.status, 'NOT_DETECTED');
  });

  console.log(`Phase 7B.3.4.13 Results: ${passed}/${passed + failed} Passed`);
  return { passed, failed };
}

if (process.argv[1] && process.argv[1].endsWith('phase7b3_4_13.test.js')) {
  runPhase7B3_4_13Tests().then(({ failed }) => {
    process.exit(failed > 0 ? 1 : 0);
  });
}
