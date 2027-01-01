// ============================================================
// NetQ Check — Phase 10E: Python OCR Pipeline Client Tests
// Verifies orchestration (/ocr/health -> /ocr/extract -> /ocr/parse -> /ocr/normalize),
// zero duplicate /preprocess calls, multi-image IDs, conflict mapping, and explicit errors.
// ============================================================

import assert from 'node:assert/strict';
import { runPythonOcrPipeline } from '../ocr/pythonOcrPipelineService.js';
import { PythonBackendError } from '../imageProcessing/pythonPreprocessService.js';
import { resolvePersistentImageUrl } from '../evidence/imageLifecycleStore.js';
import { resolveDeclarationDisplayState } from '../inspection/dataFusionService.js';

let passed = 0;
let failed = 0;

async function test(name, fn) {
  try {
    await fn();
    console.log(`  ✓ PASS: ${name}`);
    passed++;
  } catch (err) {
    console.error(`  ✗ FAIL: ${name}\n    ${err.message}`);
    failed++;
  }
}

const originalFetch = globalThis.fetch;

console.log('\n--- Running Phase 10E Python OCR Pipeline Tests ---');

await test('1. Orchestrates health, extract, parse, and normalize without /preprocess', async () => {
  const calledUrls = [];
  globalThis.fetch = async (url, init) => {
    calledUrls.push(url);
    if (url.endsWith('/ocr/health')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({ status: 'ok', tesseract_installed: true, tesseract_version: '5.5.3' }),
      };
    }
    if (url.endsWith('/ocr/extract')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          success: true,
          raw_text: 'Nutrela Soya\nNet Qty: 200 g',
          lines: [{ text: 'Net Qty: 200 g', bbox: { x: 10, y: 20, width: 30, height: 5 } }],
          confidence: 0.72,
          processing_time_ms: 450,
          image_metadata: {
            opencvVersion: '5.1.0',
            originalWidth: 450,
            originalHeight: 600,
            processedWidth: 900,
            processedHeight: 1200,
            pipeline: ['upscale_cubic', 'grayscale'],
            orientation: { appliedRotation: 180 },
          },
        }),
      };
    }
    if (url.endsWith('/ocr/parse')) {
      const body = JSON.parse(init.body);
      assert.equal(body.images.length, 2);
      assert.equal(body.images[0].source_image_id, 'IMG-F');
      assert.equal(body.images[1].source_image_type, 'Back Label');
      return {
        ok: true,
        status: 200,
        json: async () => ({
          success: true,
          hasConflicts: false,
          conflicts: [],
          rejectedCandidates: [],
          unifiedData: {
            netQuantity: {
              value: '200 g',
              originalValue: 'Net Qty: 200 g',
              confidence: 0.95,
              status: 'DETECTED',
              sourceImageId: 'IMG-B',
              sourceImageType: 'Back Label',
              boundingBox: { x: 10, y: 20, width: 30, height: 5, isRealCoordinate: true },
              manualVerificationRequired: false,
              rejectedAsNoise: false,
            },
          },
        }),
      };
    }
    if (url.endsWith('/ocr/normalize')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          success: true,
          normalized: {
            netQuantity: {
              key: 'netQuantity',
              value: '200 g',
              normalizedValue: '200 g',
              canonicalValue: 200,
              canonicalUnit: 'g',
              originalValue: 'Net Qty: 200 g',
              confidence: 0.95,
              status: 'DETECTED',
              sourceImageId: 'IMG-B',
              sourceImageType: 'Back Label',
              boundingBox: { x: 10, y: 20, width: 30, height: 5, isRealCoordinate: true },
              manualVerificationRequired: false,
              rejectedAsNoise: false,
            },
          },
        }),
      };
    }
    throw new Error(`Unexpected URL: ${url}`);
  };

  const mockImages = [
    { imageId: 'IMG-F', imageType: 'Front Label', fileName: 'front.webp', file: new Blob(['f'], { type: 'image/webp' }) },
    { imageId: 'IMG-B', imageType: 'Back Label', fileName: 'back.webp', file: new Blob(['b'], { type: 'image/webp' }) },
  ];

  const result = await runPythonOcrPipeline(mockImages);
  assert.equal(calledUrls.some((u) => u.endsWith('/preprocess')), false);
  assert.equal(result.fusionResult.unifiedData.netQuantity.normalizedValue, '200 g');
  assert.equal(result.fusionResult.unifiedData.netQuantity.sourceImageId, 'IMG-B');
  assert.equal(result.preprocessReport.length, 2);
});

await test('2. Throws explicit PythonBackendError when Flask is unreachable (no silent JS fallback)', async () => {
  globalThis.fetch = async () => {
    throw new TypeError('Failed to fetch');
  };
  const mockImages = [
    { imageId: 'IMG-1', imageType: 'Front Label', fileName: 'a.webp', file: new Blob(['x'], { type: 'image/webp' }) },
  ];
  await assert.rejects(
    () => runPythonOcrPipeline(mockImages),
    (err) => err instanceof PythonBackendError && err.code === 'PYTHON_BACKEND_UNAVAILABLE'
  );
});

await test('3. Throws explicit error when Tesseract is unavailable on backend (503)', async () => {
  globalThis.fetch = async () => ({
    ok: false,
    status: 503,
    json: async () => ({ status: 'unavailable', tesseract_installed: false, error: 'Tesseract missing' }),
  });
  const mockImages = [
    { imageId: 'IMG-1', imageType: 'Front Label', fileName: 'a.webp', file: new Blob(['x'], { type: 'image/webp' }) },
  ];
  await assert.rejects(
    () => runPythonOcrPipeline(mockImages),
    (err) => err instanceof PythonBackendError && err.code === 'PYTHON_OCR_UNAVAILABLE'
  );
});

await test('4. resolvePersistentImageUrl avoids stale blob URLs after reload and uses persisted fallback', async () => {
  const resolved = resolvePersistentImageUrl({
    imageId: 'IMG-UNREGISTERED',
    candidateUrl: 'blob:http://127.0.0.1:5173/dead-uuid',
    fallbackUrl: 'data:image/jpeg;base64,/9j/4AAQ',
  });
  assert.equal(resolved, 'data:image/jpeg;base64,/9j/4AAQ');
});

await test('5. resolveDeclarationDisplayState separates DETECTED, NEEDS_REVIEW, NOT_DETECTED, REJECTED_NOISE, and MANUALLY_VERIFIED', async () => {
  const highOcr = resolveDeclarationDisplayState({ value: 'Patanjali Foods Limited', confidence: 0.92 }, null);
  assert.equal(highOcr.verificationStatus, 'DETECTED');

  // The detector badge reflects the displayed confidence, even when an
  // independent parser/compliance manual-review flag is present.
  for (const [confidence, status, color] of [
    [0, 'NOT_DETECTED', 'error'],
    [0.30, 'NOT_DETECTED', 'error'],
    [0.49, 'NOT_DETECTED', 'error'],
    [0.50, 'NEEDS_REVIEW', 'warning'],
    [0.53, 'NEEDS_REVIEW', 'warning'],
    [0.58, 'NEEDS_REVIEW', 'warning'],
    [0.64, 'NEEDS_REVIEW', 'warning'],
    [0.73, 'NEEDS_REVIEW', 'warning'],
    [0.74, 'NEEDS_REVIEW', 'warning'],
    [0.745, 'DETECTED', 'success'],
    [0.75, 'DETECTED', 'success'],
    [0.78, 'DETECTED', 'success'],
    [0.80, 'DETECTED', 'success'],
    [0.85, 'DETECTED', 'success'],
    [1, 'DETECTED', 'success'],
  ]) {
    for (const manualVerificationRequired of [false, true]) {
      const field = { value: 'Nutrela Soya', confidence, manualVerificationRequired };
      const ui = resolveDeclarationDisplayState(field, null);
      assert.equal(ui.verificationStatus, status, `Status at ${confidence}`);
      assert.equal(ui.confidenceColor, color, `Color at ${confidence}`);
      assert.equal(ui.needsManualReview, status === 'NEEDS_REVIEW');
      assert.equal(ui.manualVerificationRequired, manualVerificationRequired);
      assert.equal(ui.displayVal, field.value);
      assert.equal(ui.conf, confidence);
    }
  }

  const missing = resolveDeclarationDisplayState({ value: null, confidence: 0 }, null);
  assert.equal(missing.verificationStatus, 'NOT_DETECTED');
  assert.equal(missing.confidenceColor, 'error');

  const rejected = resolveDeclarationDisplayState({ value: null, confidence: 0, rejectedAsNoise: true }, null);
  assert.equal(rejected.verificationStatus, 'REJECTED_NOISE');
  assert.equal(rejected.confidenceColor, 'error');

  const manual = resolveDeclarationDisplayState(
    { value: null, confidence: 0, originalValue: null },
    { value: '200 g', confidence: 0.85, manualOverride: true, manualVerificationRequired: false }
  );
  assert.equal(manual.verificationStatus, 'MANUALLY_VERIFIED');
  assert.equal(manual.confidenceColor, 'success');

  const invalidPrice = { value: '₹-55', confidence: 0.95, parsedDetails: { valid: false, reason: 'negative_price' }, rejectionReason: 'negative_price' };
  assert.equal(resolveDeclarationDisplayState(invalidPrice, null).verificationStatus, 'NEEDS_REVIEW');
  assert.equal(resolveDeclarationDisplayState({ ...invalidPrice, confidence: .30 }, null).verificationStatus, 'NOT_DETECTED');
  assert.equal(resolveDeclarationDisplayState(invalidPrice, { value: '₹55', confidence: 0.95, manualOverride: true }).verificationStatus, 'MANUALLY_VERIFIED');
  const badExpiry = resolveDeclarationDisplayState({ value: '24-08-26', confidence: .95, rejectionReason: 'expiry_before_manufacture' }, null);
  assert.equal(badExpiry.verificationStatus, 'NEEDS_REVIEW');
  assert.equal(badExpiry.confidenceColor, 'warning');

  const conflict = resolveDeclarationDisplayState({ value: '₹55', confidence: 0.50, conflictDetected: true }, null);
  assert.equal(conflict.isConflict, true);
  assert.equal(conflict.confidenceColor, 'error');
});

await test('6. Concurrency preserves image order and session ocrCache eliminates duplicate /ocr/extract calls', async () => {
  let extractCalls = 0;
  globalThis.fetch = async (url, init) => {
    if (url.endsWith('/ocr/health')) {
      return { ok: true, status: 200, json: async () => ({ status: 'ok', tesseract_installed: true }) };
    }
    if (url.endsWith('/ocr/extract')) {
      extractCalls += 1;
      const form = init.body;
      const imgId = form.get('imageId') || 'IMG';
      return {
        ok: true,
        status: 200,
        json: async () => ({
          success: true,
          raw_text: `Text for ${imgId}`,
          lines: [{ text: `Text for ${imgId}`, confidence: 0.9, bbox: { x: 1, y: 1, width: 10, height: 5 } }],
          confidence: 0.9,
          processing_time_ms: 20,
          image_metadata: { opencvVersion: '5.1.0', orientation: { appliedRotation: 0 } },
        }),
      };
    }
    if (url.endsWith('/ocr/parse')) {
      const body = JSON.parse(init.body);
      assert.deepEqual(
        body.images.map((i) => i.source_image_id),
        ['IMG-1', 'IMG-2', 'IMG-3']
      );
      return {
        ok: true,
        status: 200,
        json: async () => ({ success: true, hasConflicts: false, conflicts: [], rejectedCandidates: [], unifiedData: {} }),
      };
    }
    if (url.endsWith('/ocr/normalize')) {
      return { ok: true, status: 200, json: async () => ({ success: true, normalized: {} }) };
    }
    throw new Error(`Unexpected URL: ${url}`);
  };

  const imgs = [
    { imageId: 'IMG-1', imageType: 'Front Label', fileName: '1.webp', fileSize: 10, file: new Blob(['1']) },
    { imageId: 'IMG-2', imageType: 'Back Label', fileName: '2.webp', fileSize: 20, file: new Blob(['2']) },
    { imageId: 'IMG-3', imageType: 'Side Panel', fileName: '3.webp', fileSize: 30, file: new Blob(['3']) },
  ];
  const cache = new Map();
  const r1 = await runPythonOcrPipeline(imgs, { concurrency: 2, ocrCache: cache, scanId: 'SCN-C1' });
  assert.equal(extractCalls, 3);
  assert.equal(r1.timings.perImage.filter((x) => x.cacheHit).length, 0);

  const r2 = await runPythonOcrPipeline(imgs, { concurrency: 2, ocrCache: cache, scanId: 'SCN-C2' });
  assert.equal(extractCalls, 3);
  assert.equal(r2.timings.perImage.filter((x) => x.cacheHit).length, 3);
});

globalThis.fetch = originalFetch;

console.log(`Phase 10E Results: ${passed}/${passed + failed} Passed`);
if (failed > 0) process.exit(1);
