// ============================================================
// NetQ Check — OCR Benchmark Scoring & Report Formatter
// Pure ESM module used by the browser benchmark runner and tests.
// ============================================================

import { normalizeForEquivalence } from '../../src/services/inspection/dataFusionService.js';

export const DECLARATION_FIELDS = [
  'productName',
  'brand',
  'netQuantity',
  'mrp',
  'manufacturer',
  'manufactureDate',
  'expiryDate',
  'consumerCare',
  'countryOfOrigin',
  'unitSalePrice',
];

export const STATUTORY_EQUIVALENCE_FIELDS = new Set([
  'mrp',
  'netQuantity',
  'countryOfOrigin',
  'manufactureDate',
  'expiryDate',
  'unitSalePrice',
]);

const DEVANAGARI_REGEX = /[\u0900-\u097F]/;

export function normalizeTextField(value) {
  if (value === null || value === undefined) return '';
  return String(value).trim().toLowerCase().replace(/\s+/g, ' ');
}

export function normalizeFieldForComparison(fieldKey, value) {
  if (value === null || value === undefined) return '';
  if (STATUTORY_EQUIVALENCE_FIELDS.has(fieldKey)) {
    return normalizeForEquivalence(value);
  }
  return normalizeTextField(value);
}

function levenshteinDistance(seqA, seqB) {
  const m = seqA.length;
  const n = seqB.length;
  if (m === 0) return n;
  if (n === 0) return m;

  let prev = new Array(n + 1);
  let curr = new Array(n + 1);
  for (let j = 0; j <= n; j++) prev[j] = j;

  for (let i = 1; i <= m; i++) {
    curr[0] = i;
    for (let j = 1; j <= n; j++) {
      const cost = seqA[i - 1] === seqB[j - 1] ? 0 : 1;
      curr[j] = Math.min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost);
    }
    [prev, curr] = [curr, prev];
  }
  return prev[n];
}

export function computeCER(groundTruth, extracted) {
  const gt = String(groundTruth ?? '').trim().replace(/\s+/g, ' ');
  const ext = String(extracted ?? '').trim().replace(/\s+/g, ' ');
  if (gt.length === 0) return null;
  if (ext.length === 0) return 1.0;
  const dist = levenshteinDistance([...gt], [...ext]);
  return Math.round((dist / gt.length) * 10000) / 10000;
}

export function computeWER(groundTruth, extracted) {
  const gtWords = String(groundTruth ?? '').trim().split(/\s+/).filter(Boolean);
  const extWords = String(extracted ?? '').trim().split(/\s+/).filter(Boolean);
  if (gtWords.length === 0) return null;
  if (extWords.length === 0) return 1.0;
  const dist = levenshteinDistance(gtWords, extWords);
  return Math.round((dist / gtWords.length) * 10000) / 10000;
}

export function scoreField(fieldKey, gtValue, extractedEntry) {
  const extractedValRaw =
    extractedEntry && typeof extractedEntry === 'object'
      ? extractedEntry.value ?? null
      : extractedEntry ?? null;
  const extractedValue =
    extractedValRaw !== null && extractedValRaw !== undefined && String(extractedValRaw).trim() !== ''
      ? String(extractedValRaw).trim()
      : null;
  const confidence =
    extractedEntry && typeof extractedEntry === 'object' && typeof extractedEntry.confidence === 'number'
      ? extractedEntry.confidence
      : null;

  if (gtValue === null || gtValue === undefined) {
    return {
      field: fieldKey,
      groundTruth: null,
      extracted: extractedValue,
      confidence,
      excluded: true,
      exclusionReason: 'null_ground_truth',
      detected: extractedValue !== null,
      exactMatch: null,
      normalizedMatch: null,
      cer: null,
      wer: null,
      languageLimitation: false,
      languageNote: null,
    };
  }

  const gtStr = String(gtValue).trim();
  const hasDevanagari = DEVANAGARI_REGEX.test(gtStr);
  const detected = extractedValue !== null;
  const exactMatch = detected ? extractedValue === gtStr : false;

  let normalizedMatch = false;
  if (detected) {
    const normGt = normalizeFieldForComparison(fieldKey, gtStr);
    const normExt = normalizeFieldForComparison(fieldKey, extractedValue);
    normalizedMatch = normGt !== '' && normGt === normExt;
  }

  const cer = computeCER(gtStr, extractedValue ?? '');
  const wer = computeWER(gtStr, extractedValue ?? '');

  return {
    field: fieldKey,
    groundTruth: gtStr,
    extracted: extractedValue,
    confidence,
    excluded: false,
    exclusionReason: null,
    detected,
    exactMatch,
    normalizedMatch,
    cer,
    wer,
    languageLimitation: hasDevanagari,
    languageNote: hasDevanagari
      ? "Ground truth contains Devanagari/Hindi script while production OCR worker uses 'eng' only."
      : null,
  };
}

function summarizeFieldResults(fieldResults) {
  const scored = fieldResults.filter((f) => !f.excluded);
  const excluded = fieldResults.filter((f) => f.excluded);
  const languageLimited = scored.filter((f) => f.languageLimitation);
  const denom = scored.length;

  const detectedCount = scored.filter((f) => f.detected).length;
  const exactMatchCount = scored.filter((f) => f.exactMatch).length;
  const normalizedMatchCount = scored.filter((f) => f.normalizedMatch).length;
  const cerValues = scored.map((f) => f.cer).filter((v) => typeof v === 'number');
  const werValues = scored.map((f) => f.wer).filter((v) => typeof v === 'number');

  return {
    totalFields: fieldResults.length,
    scoredDenominator: denom,
    excludedNullCount: excluded.length,
    languageLimitationCount: languageLimited.length,
    detectedCount,
    exactMatchCount,
    normalizedMatchCount,
    coverageRate: denom > 0 ? Math.round((detectedCount / denom) * 10000) / 10000 : null,
    exactMatchRate: denom > 0 ? Math.round((exactMatchCount / denom) * 10000) / 10000 : null,
    normalizedMatchRate: denom > 0 ? Math.round((normalizedMatchCount / denom) * 10000) / 10000 : null,
    meanCER:
      cerValues.length > 0
        ? Math.round((cerValues.reduce((a, b) => a + b, 0) / cerValues.length) * 10000) / 10000
        : null,
    meanWER:
      werValues.length > 0
        ? Math.round((werValues.reduce((a, b) => a + b, 0) / werValues.length) * 10000) / 10000
        : null,
  };
}

export function scoreImageResult({
  imageMeta,
  ocrResult,
  qualityResult = null,
  durationMs = null,
  error = null,
}) {
  const failed = Boolean(error) || !ocrResult || ocrResult.success === false;
  const extractedData = ocrResult?.extractedData || {};
  const fields = DECLARATION_FIELDS.map((key) =>
    scoreField(key, imageMeta.visibleDeclarations?.[key] ?? null, extractedData[key])
  );

  const summary = summarizeFieldResults(fields);
  const appliedRotation =
    typeof ocrResult?.appliedRotation === 'number' ? ocrResult.appliedRotation : null;
  const rotationMatch =
    !failed && appliedRotation !== null ? appliedRotation === imageMeta.expectedRotation : null;

  return {
    imageId: imageMeta.imageId,
    file: imageMeta.file,
    labelSide: imageMeta.labelSide,
    qualityCategory: imageMeta.qualityCategory,
    hasSmallPrint: imageMeta.hasSmallPrint,
    expectedRotation: imageMeta.expectedRotation,
    appliedRotation,
    rotationMatch,
    status: failed ? 'FAILED' : 'OK',
    error: error ? String(error.message || error) : ocrResult?.error || null,
    durationMs: typeof durationMs === 'number' ? Math.round(durationMs) : null,
    passesExecuted:
      typeof ocrResult?.passesExecuted === 'number' ? ocrResult.passesExecuted : null,
    isSharpened: typeof ocrResult?.isSharpened === 'boolean' ? ocrResult.isSharpened : null,
    earlyStopped: typeof ocrResult?.earlyStopped === 'boolean' ? ocrResult.earlyStopped : null,
    imageQualityAnalysis: qualityResult
      ? {
          quality: qualityResult.quality,
          score: qualityResult.score,
          flags: qualityResult.flags || [],
          warnings: qualityResult.warnings || (qualityResult.warning ? [qualityResult.warning] : []),
        }
      : null,
    summary,
    fields,
  };
}

export function scoreProductResult({
  productMeta,
  imageResults,
  fusionResult,
  durationMs = null,
}) {
  const unifiedData = fusionResult?.unifiedData || {};
  const fields = DECLARATION_FIELDS.map((key) =>
    scoreField(key, productMeta.productGroundTruth?.[key] ?? null, unifiedData[key])
  );
  const summary = summarizeFieldResults(fields);

  return {
    productGroupId: productMeta.productGroupId,
    categoryId: productMeta.categoryId,
    durationMs: typeof durationMs === 'number' ? Math.round(durationMs) : null,
    hasConflicts: Boolean(fusionResult?.hasConflicts),
    conflictCount: Array.isArray(fusionResult?.conflicts) ? fusionResult.conflicts.length : 0,
    expectedConflictCount: Array.isArray(productMeta.expectedConflicts)
      ? productMeta.expectedConflicts.length
      : 0,
    summary,
    fields,
    images: imageResults,
  };
}

function computeAggregateBlock(items) {
  const allFields = items.flatMap((it) => it.fields);
  const micro = summarizeFieldResults(allFields);

  const validUnits = items.filter((it) => it.summary.scoredDenominator > 0);
  const macroDenom = validUnits.length;
  const meanOf = (fn) => {
    const vals = validUnits.map(fn).filter((v) => typeof v === 'number');
    return vals.length > 0
      ? Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10000) / 10000
      : null;
  };

  return {
    micro,
    macro: {
      macroDenominator: macroDenom,
      coverageRate: meanOf((it) => it.summary.coverageRate),
      exactMatchRate: meanOf((it) => it.summary.exactMatchRate),
      normalizedMatchRate: meanOf((it) => it.summary.normalizedMatchRate),
      meanCER: meanOf((it) => it.summary.meanCER),
      meanWER: meanOf((it) => it.summary.meanWER),
    },
  };
}

export function buildBenchmarkReport({
  datasetVersion,
  gitHead = '926399b',
  runnerMode = 'browser-chromium',
  browserInfo = null,
  executedAt = new Date().toISOString(),
  productResults = [],
}) {
  const allImages = productResults.flatMap((p) => p.images || []);
  const failedImages = allImages.filter((i) => i.status === 'FAILED');
  const rotEvaluated = allImages.filter((i) => i.rotationMatch !== null);
  const rotCorrect = rotEvaluated.filter((i) => i.rotationMatch === true).length;
  const durationsImg = allImages.map((i) => i.durationMs).filter((d) => typeof d === 'number');
  const durationsProd = productResults.map((p) => p.durationMs).filter((d) => typeof d === 'number');

  return {
    metadata: {
      datasetVersion,
      gitHead,
      runnerMode,
      executedAt,
      browserInfo,
      disclaimer:
        'OCR benchmark metrics measure extraction fidelity against draft ground truth and do not constitute legal compliance certification.',
    },
    summary: {
      totalProducts: productResults.length,
      totalImages: allImages.length,
      succeededImages: allImages.length - failedImages.length,
      failedImageCount: failedImages.length,
      rotationEvaluatedCount: rotEvaluated.length,
      rotationCorrectCount: rotCorrect,
      rotationAccuracy:
        rotEvaluated.length > 0
          ? Math.round((rotCorrect / rotEvaluated.length) * 10000) / 10000
          : null,
      meanImageLatencyMs:
        durationsImg.length > 0
          ? Math.round(durationsImg.reduce((a, b) => a + b, 0) / durationsImg.length)
          : null,
      meanProductLatencyMs:
        durationsProd.length > 0
          ? Math.round(durationsProd.reduce((a, b) => a + b, 0) / durationsProd.length)
          : null,
      perImageAggregates: computeAggregateBlock(allImages),
      perProductAggregates: computeAggregateBlock(productResults),
    },
    products: productResults,
  };
}

function fmtPct(v) {
  return typeof v === 'number' ? `${(v * 100).toFixed(1)}%` : 'N/A';
}

function fmtNum(v) {
  return typeof v === 'number' ? v.toFixed(3) : 'N/A';
}

export function renderBenchmarkMarkdown(report) {
  const { metadata, summary, products } = report;
  const imgMicro = summary.perImageAggregates.micro;
  const imgMacro = summary.perImageAggregates.macro;
  const prodMicro = summary.perProductAggregates.micro;
  const prodMacro = summary.perProductAggregates.macro;

  const lines = [
    '# NetQ Check — Baseline OCR Benchmark Report',
    '',
    `- **Dataset Version:** \`${metadata.datasetVersion}\``,
    `- **Git HEAD:** \`${metadata.gitHead}\``,
    `- **Runner Mode:** \`${metadata.runnerMode}\``,
    `- **Executed At:** \`${metadata.executedAt}\``,
    `- **Browser / Runtime:** ${metadata.browserInfo || 'Unavailable'}`,
    `- **Note:** ${metadata.disclaimer}`,
    '',
    '## Summary Metrics',
    '',
    `- **Images:** ${summary.succeededImages}/${summary.totalImages} succeeded (${summary.failedImageCount} failed)`,
    `- **Rotation Accuracy:** ${summary.rotationCorrectCount}/${summary.rotationEvaluatedCount} (${fmtPct(summary.rotationAccuracy)})`,
    `- **Mean Latency:** ${summary.meanImageLatencyMs ?? 'N/A'} ms/image · ${summary.meanProductLatencyMs ?? 'N/A'} ms/product`,
    `- **Excluded Null Fields:** ${imgMicro.excludedNullCount} (per-image) · ${prodMicro.excludedNullCount} (per-product)`,
    `- **Language Limitations (non-English / Devanagari):** ${imgMicro.languageLimitationCount} (per-image) · ${prodMicro.languageLimitationCount} (per-product)`,
    '',
    '| Scope | Denominator | Coverage | Exact Match | Normalized Match | Mean CER | Mean WER |',
    '|---|---:|---:|---:|---:|---:|---:|',
    `| Per-Image Micro | ${imgMicro.scoredDenominator} fields | ${fmtPct(imgMicro.coverageRate)} | ${fmtPct(imgMicro.exactMatchRate)} | ${fmtPct(imgMicro.normalizedMatchRate)} | ${fmtNum(imgMicro.meanCER)} | ${fmtNum(imgMicro.meanWER)} |`,
    `| Per-Image Macro | ${imgMacro.macroDenominator} images | ${fmtPct(imgMacro.coverageRate)} | ${fmtPct(imgMacro.exactMatchRate)} | ${fmtPct(imgMacro.normalizedMatchRate)} | ${fmtNum(imgMacro.meanCER)} | ${fmtNum(imgMacro.meanWER)} |`,
    `| Per-Product Fused Micro | ${prodMicro.scoredDenominator} fields | ${fmtPct(prodMicro.coverageRate)} | ${fmtPct(prodMicro.exactMatchRate)} | ${fmtPct(prodMicro.normalizedMatchRate)} | ${fmtNum(prodMicro.meanCER)} | ${fmtNum(prodMicro.meanWER)} |`,
    `| Per-Product Fused Macro | ${prodMacro.macroDenominator} products | ${fmtPct(prodMacro.coverageRate)} | ${fmtPct(prodMacro.exactMatchRate)} | ${fmtPct(prodMacro.normalizedMatchRate)} | ${fmtNum(prodMacro.meanCER)} | ${fmtNum(prodMacro.meanWER)} |`,
    '',
    '## Product & Image Breakdown',
    '',
  ];

  for (const prod of products) {
    lines.push(`### ${prod.productGroupId} (${prod.categoryId}) — ${prod.durationMs ?? 'N/A'} ms`);
    lines.push(
      `- Fused Coverage: ${fmtPct(prod.summary.coverageRate)} | Exact: ${fmtPct(prod.summary.exactMatchRate)} | Normalized: ${fmtPct(prod.summary.normalizedMatchRate)} | Excluded Null: ${prod.summary.excludedNullCount}`
    );
    lines.push('');
    lines.push('| Field | Ground Truth | Extracted | Conf | Exact | Norm | CER | WER | Excluded |');
    lines.push('|---|---|---|---:|:---:|:---:|---:|---:|:---:|');
    for (const f of prod.fields) {
      const gtCell = f.groundTruth === null ? '`null`' : f.groundTruth.replace(/\|/g, '\\|');
      const extCell = f.extracted === null ? '`null`' : f.extracted.replace(/\|/g, '\\|');
      const confCell = typeof f.confidence === 'number' ? `${Math.round(f.confidence * 100)}%` : 'N/A';
      lines.push(
        `| ${f.field}${f.languageLimitation ? ' *(HI/eng-lim)*' : ''} | ${gtCell} | ${extCell} | ${confCell} | ${f.excluded ? '-' : f.exactMatch ? 'PASS' : 'FAIL'} | ${f.excluded ? '-' : f.normalizedMatch ? 'PASS' : 'FAIL'} | ${fmtNum(f.cer)} | ${fmtNum(f.wer)} | ${f.excluded ? 'Yes' : 'No'} |`
      );
    }
    lines.push('');
    for (const img of prod.images) {
      lines.push(
        `- **${img.imageId}** (\`${img.file}\`, ${img.labelSide}): status=${img.status}, rot=${img.appliedRotation ?? 'N/A'}°/${img.expectedRotation}°, passes=${img.passesExecuted ?? 'N/A'}, latency=${img.durationMs ?? 'N/A'} ms, coverage=${fmtPct(img.summary.coverageRate)}, normMatch=${fmtPct(img.summary.normalizedMatchRate)}${img.error ? `, error="${img.error}"` : ''}`
      );
    }
    lines.push('');
  }

  return lines.join('\n');
}
