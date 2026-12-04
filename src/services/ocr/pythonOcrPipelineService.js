// ============================================================
// NetQ Check — Phase 10E: Python OCR Pipeline Client Service
// Orchestrates:
//   1. Image upload validation & OCR health check (GET /ocr/health)
//   2. Python OCR extraction + OpenCV + Orientation (POST /ocr/extract)
//   3. Python declaration parsing + multi-image fusion (POST /ocr/parse)
//   4. Python canonical normalization & validation (POST /ocr/normalize)
// Zero duplicate preprocessing; preserves original images & coordinates.
// ============================================================

import {
  DEFAULT_PYTHON_BACKEND_URL,
  PythonBackendError,
} from '../imageProcessing/pythonPreprocessService.js';
import { buildAuthedFetchOptions, notifyAuthInvalidated } from '../auth/sessionToken.js';

function createAbortError(message = 'Python OCR pipeline aborted') {
  const err = new Error(message);
  err.name = 'AbortError';
  return err;
}

async function fetchJsonOrThrow(url, options, fallbackMsg, signal) {
  let response;
  try {
    response = await fetch(url, buildAuthedFetchOptions({ ...options, signal }));
  } catch (err) {
    if (err?.name === 'AbortError' || signal?.aborted) {
      throw createAbortError();
    }
    throw new PythonBackendError(fallbackMsg, 'PYTHON_BACKEND_UNAVAILABLE');
  }

  let payload = null;
  try {
    payload = await response.json();
  } catch (_) {
    payload = null;
  }

  if (!response.ok) {
    const detail =
      payload?.errors?.join('; ') ||
      payload?.error ||
      `HTTP ${response.status}`;
    const errCode =
      payload?.code ||
      (response.status === 401
        ? 'UNAUTHORIZED'
        : response.status === 403
          ? 'FORBIDDEN'
          : response.status === 503
            ? 'PYTHON_OCR_UNAVAILABLE'
            : 'PYTHON_PIPELINE_ERROR');
    if (response.status === 401) {
      notifyAuthInvalidated({ status: 401, code: errCode, message: detail });
    }
    throw new PythonBackendError(detail, errCode, response.status);
  }

  return payload;
}

/**
 * Checks GET /ocr/health to confirm Flask + native Tesseract are operational.
 */
export async function checkPythonOcrHealth({
  baseUrl = DEFAULT_PYTHON_BACKEND_URL,
  signal,
} = {}) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 15000);
  const onParentAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) {
      clearTimeout(timeoutId);
      throw createAbortError();
    }
    signal.addEventListener('abort', onParentAbort, { once: true });
  }

  try {
    const payload = await fetchJsonOrThrow(
      `${baseUrl}/ocr/health`,
      { method: 'GET' },
      `Python OCR backend is unavailable at ${baseUrl}. Start python-backend/app.py and ensure Tesseract is configured.`,
      controller.signal
    );
    if (!payload?.tesseract_installed) {
      throw new PythonBackendError(
        payload?.error || 'Native Tesseract OCR executable is not installed or configured on the Python backend.',
        'TESSERACT_UNAVAILABLE'
      );
    }
    return payload;
  } finally {
    clearTimeout(timeoutId);
    if (signal) {
      signal.removeEventListener('abort', onParentAbort);
    }
  }
}

/**
 * Runs POST /ocr/extract on an uploaded image (OpenCV + orientation + pytesseract).
 * Preserves original image dimensions and un-rotated bounding-box coordinates.
 */
export async function extractWithPythonOcr(
  imageFile,
  {
    baseUrl = DEFAULT_PYTHON_BACKEND_URL,
    language = 'eng',
    psm = 11,
    scanId = '',
    imageId = '',
    imageType = '',
    signal,
  } = {}
) {
  if (!imageFile) {
    throw new PythonBackendError('No image file provided for Python OCR extraction.', 'MISSING_IMAGE');
  }

  const formData = new FormData();
  const fileName = imageFile.name || 'label.png';
  formData.append('image', imageFile, fileName);
  formData.append('language', language);
  formData.append('psm', String(psm));
  if (scanId) formData.append('scanId', String(scanId));
  if (imageId) formData.append('imageId', String(imageId));
  if (imageType) formData.append('imageType', String(imageType));

  const payload = await fetchJsonOrThrow(
    `${baseUrl}/ocr/extract`,
    { method: 'POST', body: formData },
    `Python OCR extraction failed: backend unreachable at ${baseUrl}.`,
    signal
  );

  if (!payload?.success) {
    const msg = payload?.errors?.join('; ') || 'Python OCR extraction failed.';
    throw new PythonBackendError(msg, 'PYTHON_OCR_EXTRACT_FAILED');
  }

  return payload;
}

/**
 * Runs POST /ocr/parse for single or multi-image declaration parsing & fusion.
 */
export async function parseWithPythonBackend(
  ocrImages,
  { baseUrl = DEFAULT_PYTHON_BACKEND_URL, scanId = '', signal } = {}
) {
  if (!Array.isArray(ocrImages) || ocrImages.length === 0) {
    throw new PythonBackendError('No OCR results available to parse.', 'MISSING_OCR_DATA');
  }

  const headers = { 'Content-Type': 'application/json' };
  if (scanId) headers['X-Scan-Id'] = String(scanId);

  const payload = await fetchJsonOrThrow(
    `${baseUrl}/ocr/parse`,
    {
      method: 'POST',
      headers,
      body: JSON.stringify({ images: ocrImages }),
    },
    `Python declaration parser unreachable at ${baseUrl}.`,
    signal
  );

  if (!payload?.success) {
    throw new PythonBackendError(payload?.error || 'Python declaration parsing failed.', 'PYTHON_PARSE_FAILED');
  }

  return payload;
}

/**
 * Runs POST /ocr/normalize on parsed/fused declarations.
 */
export async function normalizeWithPythonBackend(
  declarations,
  { baseUrl = DEFAULT_PYTHON_BACKEND_URL, scanId = '', signal } = {}
) {
  const headers = { 'Content-Type': 'application/json' };
  if (scanId) headers['X-Scan-Id'] = String(scanId);

  const payload = await fetchJsonOrThrow(
    `${baseUrl}/ocr/normalize`,
    {
      method: 'POST',
      headers,
      body: JSON.stringify({ declarations }),
    },
    `Python normalization service unreachable at ${baseUrl}.`,
    signal
  );

  if (!payload?.success || !payload?.normalized) {
    throw new PythonBackendError(payload?.error || 'Python normalization failed.', 'PYTHON_NORMALIZE_FAILED');
  }

  return payload;
}

function mapNormalizedFieldToUiContract(key, normField, fusedField) {
  const field = normField || {};
  const rawFused = fusedField || {};

  // Keep human-friendly unit formatting on netQuantity if normalizedValue is canonical,
  // while exposing canonicalUnit & canonicalValue for downstream compliance/auditability.
  const displayVal = field.value ?? rawFused.value ?? null;
  const normalizedVal = field.normalizedValue ?? displayVal;

  return {
    ...rawFused,
    key,
    value: displayVal,
    normalizedValue: normalizedVal,
    canonicalValue: field.canonicalValue ?? null,
    canonicalUnit: field.canonicalUnit ?? null,
    parsedDetails: field.parsedDetails ?? null,
    originalValue: field.originalValue ?? rawFused.originalValue ?? displayVal,
    confidence: field.confidence ?? rawFused.confidence ?? 0,
    status: field.status ?? rawFused.status ?? 'NOT_DETECTED',
    sourceImageId: field.sourceImageId ?? rawFused.sourceImageId ?? null,
    sourceImageType: field.sourceImageType ?? rawFused.sourceImageType ?? null,
    boundingBox: field.boundingBox ?? rawFused.boundingBox ?? null,
    imageRegion: field.imageRegion ?? field.boundingBox ?? rawFused.imageRegion ?? null,
    manualVerificationRequired: Boolean(field.manualVerificationRequired || rawFused.manualVerificationRequired),
    rejectedAsNoise: Boolean(field.rejectedAsNoise || rawFused.rejectedAsNoise),
    rejectionReason: field.rejectionReason ?? rawFused.rejectionReason ?? null,
    manualOverride: Boolean(field.manualOverride),
    conflictDetected: Boolean(rawFused.conflictDetected),
    conflictingValues: rawFused.conflictingValues,
    onlineSellingPrice: rawFused.onlineSellingPrice ?? null,
    remarks: field.remarks || rawFused.remarks || '',
  };
}

/**
 * Full Python Pipeline Orchestrator:
 * 1. Validate images & check /ocr/health
 * 2. Extract OCR + OpenCV + orientation per image (no duplicate preprocessing)
 * 3. Parse & fuse declarations via /ocr/parse
 * 4. Normalize & validate declarations via /ocr/normalize
 * 5. Deliver structured fusionResult compatible with ScanProduct.jsx
 */
export async function runPythonOcrPipeline(
  labelImages,
  {
    baseUrl = DEFAULT_PYTHON_BACKEND_URL,
    language = 'eng',
    psm = 11,
    scanId = '',
    concurrency = 2,
    ocrCache = null,
    onStage = () => {},
    signal,
  } = {}
) {
  if (!Array.isArray(labelImages) || labelImages.length === 0) {
    throw new PythonBackendError('Please upload or capture at least one product label image.', 'MISSING_IMAGE');
  }

  const nowMs = () => (typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now());
  const roundMs = (val) => Math.round(val * 100) / 100;
  const effectiveScanId = scanId || `SCN-PIPE-${Date.now()}`;
  const pipelineStarted = nowMs();

  const tHealth0 = nowMs();
  await checkPythonOcrHealth({ baseUrl, signal });
  const healthMs = roundMs(nowMs() - tHealth0);

  const count = labelImages.length;
  const ocrItems = new Array(count);
  const rawTextSegments = new Array(count);
  const preprocessReport = new Array(count);
  const perImageTimings = new Array(count);

  const workerLimit = Math.max(1, Math.min(Number(concurrency) || 2, count));
  let cursor = 0;

  const processOne = async (idx) => {
    const img = labelImages[idx];
    if (signal?.aborted) throw createAbortError();
    onStage('ocr_extraction', img);

    const cacheKey = `${img.imageId || idx}:${img.fileName || ''}:${img.fileSize || img.file?.size || 0}:${img.file?.lastModified || 0}:${language}:${psm}`;
    const cached = ocrCache && typeof ocrCache.get === 'function' ? ocrCache.get(cacheKey) : null;

    const tImg0 = nowMs();
    let cacheHit = false;
    let ocrPayload;
    if (cached) {
      ocrPayload = cached;
      cacheHit = true;
    } else {
      ocrPayload = await extractWithPythonOcr(img.file, {
        baseUrl,
        language,
        psm,
        scanId: effectiveScanId,
        imageId: img.imageId,
        imageType: img.imageType,
        signal,
      });
      if (ocrCache && typeof ocrCache.set === 'function') {
        ocrCache.set(cacheKey, ocrPayload);
      }
    }
    const roundTripMs = roundMs(nowMs() - tImg0);

    const meta = ocrPayload.image_metadata || {};
    const appliedRot = meta.orientation?.appliedRotation || 0;
    const rotNote = appliedRot ? ` (Auto-rotated ${appliedRot}°)` : '';

    rawTextSegments[idx] =
      ocrPayload.raw_text && ocrPayload.raw_text.trim()
        ? `[${img.imageType} — ${img.fileName}${rotNote}]\n${ocrPayload.raw_text.trim()}`
        : null;

    const serverExtractMs = cacheHit ? 0 : (ocrPayload.processing_time_ms || meta.processingTimeMs || 0);
    const networkTransferMs = roundMs(Math.max(0, roundTripMs - serverExtractMs));
    perImageTimings[idx] = {
      imageId: img.imageId,
      cacheHit,
      roundTripMs,
      serverExtractMs,
      networkTransferMs,
      serverBreakdown: meta.timings || null,
    };

    preprocessReport[idx] = {
      imageId: img.imageId,
      imageType: img.imageType,
      fileName: img.fileName,
      engine: 'python-opencv',
      opencvVersion: meta.opencvVersion || 'unknown',
      originalWidth: meta.originalWidth || 0,
      originalHeight: meta.originalHeight || 0,
      processedWidth: meta.processedWidth || 0,
      processedHeight: meta.processedHeight || 0,
      pipeline: meta.pipeline || [],
      processingTimeMs: serverExtractMs,
      orientation: meta.orientation || null,
      ocrConfidence: ocrPayload.confidence,
      timings: meta.timings || null,
      cacheHit,
    };

    ocrItems[idx] = {
      raw_text: ocrPayload.raw_text || '',
      lines: ocrPayload.lines || [],
      source_image_id: img.imageId,
      source_image_type: img.imageType,
    };
  };

  const workers = Array.from({ length: workerLimit }, async () => {
    while (true) {
      if (signal?.aborted) throw createAbortError();
      const idx = cursor++;
      if (idx >= count) break;
      await processOne(idx);
    }
  });
  await Promise.all(workers);

  const filteredRawSegments = rawTextSegments.filter(Boolean);

  if (signal?.aborted) throw createAbortError();
  onStage('declaration_detection');
  const tParse0 = nowMs();
  const parseRes = await parseWithPythonBackend(ocrItems, { baseUrl, scanId: effectiveScanId, signal });
  const parseRoundTripMs = roundMs(nowMs() - tParse0);

  if (signal?.aborted) throw createAbortError();
  onStage('data_fusion');
  const tNorm0 = nowMs();
  const normRes = await normalizeWithPythonBackend(parseRes.unifiedData || {}, { baseUrl, scanId: effectiveScanId, signal });
  const normalizeRoundTripMs = roundMs(nowMs() - tNorm0);

  const tMap0 = nowMs();
  const unifiedData = {};
  const normMap = normRes.normalized || {};
  const fusedMap = parseRes.unifiedData || {};
  const allKeys = new Set([...Object.keys(fusedMap), ...Object.keys(normMap)]);

  allKeys.forEach((key) => {
    unifiedData[key] = mapNormalizedFieldToUiContract(key, normMap[key], fusedMap[key]);
  });

  const conflicts = (parseRes.conflicts || []).map((c) => {
    const occurrences = (c.values || []).map((v) => ({
      imageId: v.sourceImageId,
      imageLabel: v.sourceImageType,
      value: v.value,
      confidence: v.confidence,
    }));
    const fieldLabel = c.field
      ? c.field.replace(/([A-Z])/g, ' $1').replace(/^./, (s) => s.toUpperCase())
      : 'Declaration';
    if (unifiedData[c.field]) {
      unifiedData[c.field].conflictingValues = occurrences.map((o) => `${o.imageLabel}: ${o.value}`);
    }
    return {
      field: c.field,
      fieldLabel,
      occurrences,
      warning: 'CONFLICT DETECTED: Different non-equivalent values extracted across label images.',
    };
  });
  const frontendMapMs = roundMs(nowMs() - tMap0);
  const totalPipelineMs = roundMs(nowMs() - pipelineStarted);

  return {
    fusionResult: {
      unifiedData,
      conflicts,
      hasConflicts: Boolean(parseRes.hasConflicts || conflicts.length > 0),
      rejectedCandidates: parseRes.rejectedCandidates || [],
    },
    combinedRawText: filteredRawSegments.join('\n\n'),
    preprocessReport,
    ocrItems,
    timings: {
      scanId: effectiveScanId,
      healthMs,
      perImage: perImageTimings,
      parseRoundTripMs,
      serverParseTimings: parseRes.timings || null,
      normalizeRoundTripMs,
      serverNormalizeTimings: normRes.timings || null,
      frontendMapMs,
      totalPipelineMs,
    },
  };
}
