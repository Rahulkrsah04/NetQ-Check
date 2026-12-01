// ============================================================
// NetQ Check — Isolated Browser-Backed OCR Benchmark Runner
// Served via Vite dev server at /benchmarks/ocr-corpus/runner.html
// ============================================================

import { analyzeImageQuality, isImageBlurryOrPoor } from '../../src/services/imageProcessing/imageQualityAnalyzer.js';
import { processImage } from '../../src/services/ocrService.js';
import {
  preprocessImage,
  shouldRunSharpenRetry,
  evaluateOcrSharpenRetry,
} from '../../src/services/imageProcessing/imagePreprocessor.js';
import { fuseMultiImageScan } from '../../src/services/inspection/dataFusionService.js';
import {
  scoreImageResult,
  scoreProductResult,
  buildBenchmarkReport,
  renderBenchmarkMarkdown,
} from './benchmarkScorer.js';

const runBtn = document.getElementById('run-btn');
const statusEl = document.getElementById('status');
const logEl = document.getElementById('log-output');
const mdEl = document.getElementById('md-output');
const jsonEl = document.getElementById('json-output');
const downloadJsonEl = document.getElementById('download-json');
const downloadMdEl = document.getElementById('download-md');

function appendLog(msg) {
  const line = `[${new Date().toISOString()}] ${msg}`;
  logEl.textContent += (logEl.textContent ? '\n' : '') + line;
}

function makeTimestampSlug(isoDate) {
  return isoDate.replace(/[:.]/g, '-');
}

async function fetchCorpusImageAsFile(relativePath) {
  const url = `./${relativePath.replace(/^\.\//, '')}`;
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`Failed to fetch corpus image ${relativePath}: HTTP ${resp.status}`);
  }
  const blob = await resp.blob();
  const filename = relativePath.split('/').pop() || 'label.webp';
  return new File([blob], filename, { type: blob.type || 'image/webp' });
}

export async function executeBrowserBenchmark() {
  const executedAt = new Date().toISOString();
  statusEl.textContent = 'Loading ground-truth.draft.json...';
  logEl.textContent = '';
  appendLog('Fetching ./ground-truth.draft.json');

  const manifestResp = await fetch('./ground-truth.draft.json');
  if (!manifestResp.ok) {
    throw new Error(`Failed to load ground-truth.draft.json: HTTP ${manifestResp.status}`);
  }
  const manifest = await manifestResp.json();
  const productResults = [];

  for (const product of manifest.products || []) {
    const productStart = performance.now();
    const imageResults = [];
    const multiScanData = [];

    appendLog(`Starting product ${product.productGroupId} (${product.images.length} images)`);

    for (const imgMeta of product.images || []) {
      const imgStart = performance.now();
      statusEl.textContent = `Processing ${imgMeta.imageId}...`;
      appendLog(`Loading ${imgMeta.file} (${imgMeta.imageId})`);

      try {
        const file = await fetchCorpusImageAsFile(imgMeta.file);
        const qualityResult = await analyzeImageQuality(file);
        const isBlurry = isImageBlurryOrPoor({ quality: qualityResult });

        let ocrRes = await processImage(file, null, false, {
          imageId: imgMeta.imageId,
          imageType: imgMeta.labelSide,
          fileName: file.name,
        });

        if (shouldRunSharpenRetry({ ocrResult: ocrRes, isBlurry, isDemoPreset: false })) {
          appendLog(`Running sharpen retry for ${imgMeta.imageId}`);
          try {
            const sharpenedPrep = await preprocessImage(file, {
              grayscale: true,
              contrastEnhance: true,
              sharpen: true,
              sharpenStrength: 0.85,
            });
            try {
              if (sharpenedPrep?.processedBlob) {
                const retryRes = await processImage(sharpenedPrep.processedBlob, null, false, {
                  imageId: imgMeta.imageId,
                  imageType: imgMeta.labelSide,
                  fileName: file.name,
                });
                if (retryRes?.success) {
                  ocrRes = evaluateOcrSharpenRetry(ocrRes, retryRes);
                }
              }
            } finally {
              if (sharpenedPrep?.processedImage?.startsWith('blob:')) {
                URL.revokeObjectURL(sharpenedPrep.processedImage);
              }
            }
          } catch (retryErr) {
            appendLog(`Sharpen retry skipped for ${imgMeta.imageId}: ${retryErr.message}`);
          }
        }

        const durationMs = performance.now() - imgStart;
        imageResults.push(
          scoreImageResult({
            imageMeta: imgMeta,
            ocrResult: ocrRes,
            qualityResult,
            durationMs,
          })
        );

        multiScanData.push({
          imageId: imgMeta.imageId,
          imageType: imgMeta.labelSide,
          extractedData: ocrRes?.extractedData || {},
          rawOCRData: ocrRes?.rawOCRData,
        });

        appendLog(
          `Completed ${imgMeta.imageId} in ${Math.round(durationMs)} ms (rot=${ocrRes?.appliedRotation ?? 'N/A'}°, passes=${ocrRes?.passesExecuted ?? 'N/A'})`
        );
      } catch (err) {
        const durationMs = performance.now() - imgStart;
        appendLog(`FAILED ${imgMeta.imageId}: ${err.message}`);
        imageResults.push(
          scoreImageResult({
            imageMeta: imgMeta,
            ocrResult: null,
            qualityResult: null,
            durationMs,
            error: err,
          })
        );
      }
    }

    const fusionResult = fuseMultiImageScan(multiScanData);
    const productDurationMs = performance.now() - productStart;
    productResults.push(
      scoreProductResult({
        productMeta: product,
        imageResults,
        fusionResult,
        durationMs: productDurationMs,
      })
    );
    appendLog(`Completed fusion for ${product.productGroupId} in ${Math.round(productDurationMs)} ms`);
  }

  const report = buildBenchmarkReport({
    datasetVersion: manifest.datasetVersion || '1.0.0',
    gitHead: '926399b',
    runnerMode: 'browser-chromium',
    browserInfo: navigator.userAgent,
    executedAt,
    productResults,
  });

  const markdown = renderBenchmarkMarkdown(report);
  const slug = makeTimestampSlug(executedAt);
  const jsonText = JSON.stringify(report, null, 2);

  jsonEl.value = jsonText;
  mdEl.textContent = markdown;
  window.__OCR_BENCHMARK_REPORT__ = report;
  window.__OCR_BENCHMARK_MARKDOWN__ = markdown;

  const jsonBlobUrl = URL.createObjectURL(new Blob([jsonText], { type: 'application/json' }));
  downloadJsonEl.href = jsonBlobUrl;
  downloadJsonEl.download = `baseline-ocr-benchmark-${slug}.json`;
  downloadJsonEl.style.display = 'inline-block';

  const mdBlobUrl = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown' }));
  downloadMdEl.href = mdBlobUrl;
  downloadMdEl.download = `baseline-ocr-benchmark-${slug}.md`;
  downloadMdEl.style.display = 'inline-block';

  statusEl.textContent = `Completed (${report.summary.succeededImages}/${report.summary.totalImages} images succeeded)`;
  return report;
}

runBtn.addEventListener('click', async () => {
  runBtn.disabled = true;
  try {
    await executeBrowserBenchmark();
  } catch (err) {
    statusEl.textContent = `Benchmark aborted: ${err.message}`;
    appendLog(`FATAL: ${err.message}`);
  } finally {
    runBtn.disabled = false;
  }
});
