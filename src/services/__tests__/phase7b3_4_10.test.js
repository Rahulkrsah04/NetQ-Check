// ============================================================
// NetQ Check — Phase 7B.3.4.10 Browser-Backed Benchmark Runner
// & Scoring Engine Verification Suite
// ============================================================

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import {
  computeCER,
  computeWER,
  scoreField,
  scoreImageResult,
  scoreProductResult,
  buildBenchmarkReport,
  renderBenchmarkMarkdown,
} from '../../../benchmarks/ocr-corpus/benchmarkScorer.js';
import { fuseMultiImageScan } from '../inspection/dataFusionService.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const projectRoot = path.resolve(__dirname, '../../../');

export async function runPhase7B3_4_10Tests() {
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

  console.log('\n--- Running Phase 7B.3.4.10 Benchmark Runner & Scorer Tests ---');

  await runTest('1. All 6 corpus WEBP images and 3 product groups are discovered from ground-truth.draft.json', () => {
    const draftPath = path.join(projectRoot, 'benchmarks/ocr-corpus/ground-truth.draft.json');
    const draft = JSON.parse(fs.readFileSync(draftPath, 'utf8'));
    assert.strictEqual(draft.products.length, 3);
    const allImages = draft.products.flatMap((p) => p.images);
    assert.strictEqual(allImages.length, 6);

    for (const img of allImages) {
      const fullPath = path.join(projectRoot, 'benchmarks/ocr-corpus', img.file);
      assert(fs.existsSync(fullPath), `Expected corpus image missing: ${img.file}`);
      const buf = fs.readFileSync(fullPath);
      assert.strictEqual(buf.slice(0, 4).toString('ascii'), 'RIFF');
      assert.strictEqual(buf.slice(8, 12).toString('ascii'), 'WEBP');
    }
  });

  await runTest('2. runner.js invokes real production OCR, quality, sharpen-retry, and fusion services', () => {
    const runnerSrc = fs.readFileSync(path.join(projectRoot, 'benchmarks/ocr-corpus/runner.js'), 'utf8');
    assert(runnerSrc.includes('analyzeImageQuality'), 'runner imports analyzeImageQuality');
    assert(runnerSrc.includes('processImage'), 'runner imports processImage');
    assert(runnerSrc.includes('shouldRunSharpenRetry'), 'runner imports shouldRunSharpenRetry');
    assert(runnerSrc.includes('preprocessImage'), 'runner imports preprocessImage');
    assert(runnerSrc.includes('evaluateOcrSharpenRetry'), 'runner imports evaluateOcrSharpenRetry');
    assert(runnerSrc.includes('fuseMultiImageScan'), 'runner imports fuseMultiImageScan');
    assert(!runnerSrc.includes('isDemoPreset: true'), 'runner never uses demo presets');
  });

  await runTest('3. Statutory equivalence, text normalization, CER, and WER behave accurately', () => {
    const mrpScored = scoreField('mrp', '₹ 95.00', { value: 'Rs. 95', confidence: 0.91 });
    assert.strictEqual(mrpScored.exactMatch, false);
    assert.strictEqual(mrpScored.normalizedMatch, true);
    assert.strictEqual(mrpScored.confidence, 0.91);

    const qtyScored = scoreField('netQuantity', '200 g', { value: '0.2 kg', confidence: 0.88 });
    assert.strictEqual(qtyScored.normalizedMatch, true);

    const brandScored = scoreField('brand', 'D Mart Premia', { value: '  d mart   premia ', confidence: 0.85 });
    assert.strictEqual(brandScored.exactMatch, false);
    assert.strictEqual(brandScored.normalizedMatch, true);

    assert.strictEqual(computeCER('hello', 'hello'), 0);
    assert.strictEqual(computeCER('hello', 'helo'), 0.2);
    assert.strictEqual(computeWER('one two three', 'one two four'), 0.3333);
  });

  await runTest('4. Null ground-truth fields are excluded from denominators and never penalized for non-empty predictions', () => {
    const nullWithPred = scoreField('manufacturer', null, { value: 'Some OCR guess', confidence: 0.72 });
    assert.strictEqual(nullWithPred.excluded, true);
    assert.strictEqual(nullWithPred.exactMatch, null);
    assert.strictEqual(nullWithPred.normalizedMatch, null);
    assert.strictEqual(nullWithPred.cer, null);
    assert.strictEqual(nullWithPred.wer, null);

    const missingOcr = scoreField('mrp', '₹ 95.00', { value: '', confidence: 0 });
    assert.strictEqual(missingOcr.excluded, false);
    assert.strictEqual(missingOcr.detected, false);
    assert.strictEqual(missingOcr.extracted, null);
    assert.strictEqual(missingOcr.exactMatch, false);
    assert.strictEqual(missingOcr.normalizedMatch, false);
    assert.strictEqual(missingOcr.cer, 1);
    assert.strictEqual(missingOcr.wer, 1);
  });

  await runTest('5. Hindi Devanagari text flags language limitation without mutating worker scope', () => {
    const hindiField = scoreField('productName', 'हल्दी सुनहरी पीली हल्दी पाउडर', { value: null, confidence: 0 });
    assert.strictEqual(hindiField.languageLimitation, true);
    assert(hindiField.languageNote.includes('eng'));
  });

  await runTest('6. Failed images are recorded without aborting remaining images, fusion, or valid JSON/Markdown output', () => {
    const draft = JSON.parse(
      fs.readFileSync(path.join(projectRoot, 'benchmarks/ocr-corpus/ground-truth.draft.json'), 'utf8')
    );
    const p1 = draft.products[0];

    const img1Fail = scoreImageResult({
      imageMeta: p1.images[0],
      ocrResult: null,
      durationMs: 12,
      error: new Error('Simulated decode failure'),
    });
    assert.strictEqual(img1Fail.status, 'FAILED');
    assert.strictEqual(img1Fail.error, 'Simulated decode failure');

    const img2Ok = scoreImageResult({
      imageMeta: p1.images[1],
      ocrResult: {
        success: true,
        appliedRotation: 90,
        passesExecuted: 2,
        isSharpened: true,
        earlyStopped: false,
        extractedData: {
          brand: { value: 'D Mart Premia', confidence: 0.9 },
          netQuantity: { value: '200 g', confidence: 0.95 },
          mrp: { value: '₹ 95.00', confidence: 0.92 },
        },
      },
      durationMs: 420,
    });
    assert.strictEqual(img2Ok.status, 'OK');
    assert.strictEqual(img2Ok.rotationMatch, true);

    const fusion = fuseMultiImageScan([
      {
        imageId: p1.images[1].imageId,
        imageType: p1.images[1].labelSide,
        extractedData: {
          brand: { value: 'D Mart Premia', confidence: 0.9 },
          netQuantity: { value: '200 g', confidence: 0.95 },
          mrp: { value: '₹ 95.00', confidence: 0.92 },
        },
      },
    ]);

    const prodRes = scoreProductResult({
      productMeta: p1,
      imageResults: [img1Fail, img2Ok],
      fusionResult: fusion,
      durationMs: 450,
    });

    const report = buildBenchmarkReport({
      datasetVersion: draft.datasetVersion,
      gitHead: '926399b',
      runnerMode: 'unit-test-simulation',
      browserInfo: 'Node test harness',
      productResults: [prodRes],
    });

    assert.strictEqual(report.summary.totalImages, 2);
    assert.strictEqual(report.summary.failedImageCount, 1);
    assert.strictEqual(report.summary.succeededImages, 1);
    assert.strictEqual(report.summary.rotationAccuracy, 1);

    const parsedJson = JSON.parse(JSON.stringify(report));
    assert.strictEqual(parsedJson.products[0].productGroupId, 'PRD-BENCH-001');

    const md = renderBenchmarkMarkdown(report);
    assert(md.includes('PRD-BENCH-001'));
    assert(md.includes('Per-Image Micro'));
    assert(md.includes('Per-Product Fused Macro'));
  });

  console.log(`Phase 7B.3.4.10 Results: ${passed}/${passed + failed} Passed`);
  return { passed, failed };
}

if (process.argv[1] && process.argv[1].endsWith('phase7b3_4_10.test.js')) {
  runPhase7B3_4_10Tests().then(({ failed }) => {
    process.exit(failed > 0 ? 1 : 0);
  });
}
