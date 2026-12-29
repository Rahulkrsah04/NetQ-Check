// ============================================================
// NetQ Check — Real Image OCR Service Architecture
// Processes real user product images & Blinkit screenshots using real OCR + declaration parsing
// Demo preset fallbacks are ONLY used when explicitly selected by the user.
// ============================================================

import { parseRealImageDeclarations } from './ocr/realOcrParser.js';
import { createOcrVariantSession, validateOcrInputDimensions } from './imageProcessing/imagePreprocessor.js';

let sharedTesseractWorker = null;
let workerInitPromise = null;
let workerEpoch = 0;
let activeOcrJobs = 0;
let idleTimeoutMs = 60000;
let idleTimerId = null;
let customWorkerFactory = null;
let recognizeChain = Promise.resolve();

export function createAbortError(message = 'OCR scan aborted') {
  const err = new Error(message);
  err.name = 'AbortError';
  return err;
}

function throwIfAborted(signal) {
  if (signal?.aborted) {
    throw createAbortError();
  }
}

function clearIdleTimer() {
  if (idleTimerId !== null) {
    clearTimeout(idleTimerId);
    idleTimerId = null;
  }
}

function scheduleIdleTermination() {
  clearIdleTimer();
  if (activeOcrJobs > 0 || !sharedTesseractWorker || idleTimeoutMs <= 0) {
    return;
  }

  const targetWorker = sharedTesseractWorker;
  const targetEpoch = workerEpoch;
  idleTimerId = setTimeout(() => {
    idleTimerId = null;
    if (activeOcrJobs === 0 && sharedTesseractWorker === targetWorker && workerEpoch === targetEpoch) {
      resetSharedOcrWorker(targetWorker, targetEpoch);
    }
  }, idleTimeoutMs);

  if (typeof idleTimerId?.unref === 'function') {
    idleTimerId.unref();
  }
}

export function setOcrIdleTimeoutMs(ms) {
  idleTimeoutMs = typeof ms === 'number' && ms >= 0 ? ms : 60000;
  if (idleTimeoutMs === 0) {
    clearIdleTimer();
  }
}

export function setOcrWorkerFactory(factory) {
  customWorkerFactory = typeof factory === 'function' ? factory : null;
}

export function getOcrWorkerState() {
  return {
    hasWorker: Boolean(sharedTesseractWorker),
    isInitializing: Boolean(workerInitPromise),
    activeOcrJobs,
    workerEpoch,
    idleTimeoutMs,
    hasIdleTimer: idleTimerId !== null,
  };
}

export async function getSharedOcrWorker() {
  clearIdleTimer();
  if (sharedTesseractWorker) return sharedTesseractWorker;
  if (workerInitPromise) return workerInitPromise;

  const initEpoch = ++workerEpoch;
  const initPromise = (async () => {
    let worker;
    if (customWorkerFactory) {
      worker = await customWorkerFactory();
    } else {
      const { createWorker } = await import('tesseract.js');
      worker = await createWorker('eng', 1, { logger: () => {} });
      if (typeof worker?.setParameters === 'function') {
        await worker.setParameters({
          tessedit_pageseg_mode: '11',
          user_defined_dpi: '70',
        });
      }
    }

    // If resetSharedOcrWorker() ran while initialization was pending, terminate stale worker
    if (workerEpoch !== initEpoch) {
      try {
        await worker?.terminate?.();
      } catch { /* best-effort cleanup; failure is non-fatal */ }
      return getSharedOcrWorker();
    }

    sharedTesseractWorker = worker;
    if (workerInitPromise === initPromise) {
      workerInitPromise = null;
    }
    return worker;
  })().catch((err) => {
    if (workerEpoch === initEpoch) {
      workerInitPromise = null;
      sharedTesseractWorker = null;
    }
    throw err;
  });

  workerInitPromise = initPromise;
  return initPromise;
}

export async function resetSharedOcrWorker(expectedWorker = null, expectedEpoch = null) {
  clearIdleTimer();
  if (expectedWorker !== null && sharedTesseractWorker !== expectedWorker) {
    return;
  }
  if (expectedEpoch !== null && workerEpoch !== expectedEpoch) {
    return;
  }

  const workerToTerminate = sharedTesseractWorker;
  // Clear shared references BEFORE awaiting terminate() so new callers never receive a terminating worker
  sharedTesseractWorker = null;
  workerInitPromise = null;
  workerEpoch++;

  if (workerToTerminate) {
    try {
      await workerToTerminate.terminate();
    } catch { /* best-effort cleanup; failure is non-fatal */ }
  }
}

/**
 * Scores OCR text readability to distinguish upright text from sideways/upside-down gibberish.
 * @param {string} text
 * @param {number} [confidence=0]
 * @returns {{ score: number, wordCount: number, keywordCount: number }}
 */
export function scoreOcrReadability(text = '', confidence = 0) {
  if (!text || typeof text !== 'string') {
    return { score: 0, wordCount: 0, keywordCount: 0 };
  }

  const rawWords = text.match(/\b[a-zA-Z]{3,}\b/g) || [];
  const validWords = rawWords.filter(
    (w) => /[aeiouy]/i.test(w) && !/[bcdfghjklmnpqrstvwxz]{5,}/i.test(w)
  );
  const kwMatches =
    text.match(
      /\b(?:mrp|net|qty|quantity|weight|mfg|mfd|mkt|packed|packaging|use\s*by|best\s*before|expiry|consumer|care|toll|email|india|salt|oil|rice|atta|ingredients|nutrition|fssai|limited|ltd|pvt|edible|iodised|evaporated|tata|patanjali|nutrela|soya|chunks|granules|jeera|turmeric|haldi|product|serving|calories|protein|incl|taxes)\b/gi
    ) || [];

  const score = validWords.length * 3 + kwMatches.length * 8 + (Number(confidence) || 0) * 0.25;
  return {
    score,
    wordCount: validWords.length,
    keywordCount: kwMatches.length,
  };
}

/**
 * Transforms a normalized percentage bounding box [0..100] from a clockwise-rotated
 * OCR canvas back to the original unrotated image coordinate frame.
 * @param {Object|null} box
 * @param {number} appliedRotation - 0, 90, 180, or 270 degrees clockwise
 * @returns {Object|null}
 */
export function rotateNormalizedBox(box, appliedRotation = 0) {
  if (!box || typeof box !== 'object') return box;
  const norm = ((appliedRotation % 360) + 360) % 360;
  if (norm === 0) return box;

  const { x = 0, y = 0, width = 0, height = 0 } = box;
  let nx = x;
  let ny = y;
  let nw = width;
  let nh = height;

  if (norm === 90) {
    nx = y;
    ny = Math.max(0, 100 - (x + width));
    nw = height;
    nh = width;
  } else if (norm === 180) {
    nx = Math.max(0, 100 - (x + width));
    ny = Math.max(0, 100 - (y + height));
  } else if (norm === 270) {
    nx = Math.max(0, 100 - (y + height));
    ny = x;
    nw = height;
    nh = width;
  }

  return {
    ...box,
    x: Math.round(nx * 10) / 10,
    y: Math.round(ny * 10) / 10,
    width: Math.round(nw * 10) / 10,
    height: Math.round(nh * 10) / 10,
  };
}

function scoreFieldCandidate(fieldKey, candidate) {
  if (!candidate || !candidate.value) return -1;
  const val = String(candidate.value);
  let score = (candidate.confidence || 0.7) * 100;

  if (fieldKey === 'mrp') {
    if (candidate.status !== 'NEEDS_REVIEW') score += 30;
    if (/\.\d{2}$/.test(val)) score += 10;
  } else if (fieldKey === 'manufacturer') {
    if (/\b\d{3}\s?\d{3}\b/.test(val)) score += 30;
    if (/\b(?:ltd|limited|pvt|private|inc|corp|chemicals|consumer|products|foods)\b/i.test(val)) score += 20;
    score += Math.min(val.length, 100) * 0.25;
  } else if (fieldKey === 'consumerCare') {
    if (val.includes('|')) score += 30;
    if (/1[89]00[\s-]?\d{3,4}[\s-]?\d{3,4}/.test(val)) score += 20;
    if (/@/.test(val)) score += 15;
    score += Math.min(val.length, 60) * 0.15;
  } else if (fieldKey === 'productName') {
    const words = val.split(/\s+/).filter(Boolean);
    if (words.length >= 2 && words.length <= 6) score += 15;
    if (/\b(?:salt|oil|rice|atta|flour|butter|soap|cream|powder|biscuits|tea|coffee|milk|water|sugar|dal|masala|juice|iodised|evaporated)\b/i.test(val)) {
      score += 20;
    }
  } else if (fieldKey === 'netQuantity') {
    if (/\b(?:kg|g|l|ml|pcs)\b/i.test(val)) score += 25;
  }

  return score;
}

/**
 * Merges declaration extractions across multiple preprocessing passes of the same image.
 * Keeps the highest-quality extraction per field and keeps brand paired with winning productName.
 * @param {Array<{ passName: string, extractedData: Object }>} passResults
 * @returns {Object}
 */
export function mergePassExtractions(passResults = []) {
  if (!passResults || passResults.length === 0) {
    return parseRealImageDeclarations('');
  }
  if (passResults.length === 1) {
    return passResults[0].extractedData;
  }

  const base = { ...passResults[0].extractedData };
  const keys = [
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

  let winningProductPassIdx = 0;

  for (const key of keys) {
    if (key === 'brand') continue; // keep brand synchronized with winning productName

    let bestItem = base[key];
    let bestScore = scoreFieldCandidate(key, bestItem);
    let bestIdx = 0;

    passResults.forEach((p, idx) => {
      const candidate = p.extractedData?.[key];
      const s = scoreFieldCandidate(key, candidate);
      if (s > bestScore) {
        bestScore = s;
        bestItem = candidate;
        bestIdx = idx;
      } else if (!bestItem?.value && candidate) {
        // Keep richer NOT_DETECTED remarks (e.g. "NET QUANTITY label detected..." or onlineSellingPrice)
        if (candidate.onlineSellingPrice && !bestItem?.onlineSellingPrice) {
          bestItem = candidate;
        } else if (candidate.remarks && (!bestItem?.remarks || candidate.remarks.length > bestItem.remarks.length)) {
          bestItem = candidate;
        }
      }
    });

    base[key] = bestItem;
    if (key === 'productName') {
      winningProductPassIdx = bestIdx;
    }
  }

  if (passResults[winningProductPassIdx]?.extractedData?.brand?.value) {
    base.brand = passResults[winningProductPassIdx].extractedData.brand;
  }

  return base;
}

function extractLinesFromTesseractData(data) {
  if (Array.isArray(data?.lines) && data.lines.length > 0) {
    return data.lines;
  }
  const lines = [];
  if (Array.isArray(data?.blocks)) {
    for (const b of data.blocks) {
      for (const p of b.paragraphs || []) {
        for (const l of p.lines || []) {
          if (l) lines.push(l);
        }
      }
    }
  }
  return lines;
}

function combineUniqueRawText(passTexts = []) {
  const seen = new Set();
  const combined = [];
  for (const text of passTexts) {
    if (!text) continue;
    for (const rawLine of text.split('\n')) {
      const line = rawLine.trim();
      if (!line) continue;
      const key = line.toLowerCase().replace(/\s+/g, ' ');
      if (!seen.has(key)) {
        seen.add(key);
        combined.push(line);
      }
    }
  }
  return combined.join('\n');
}

async function recognizeTarget(workerOrProvider, target, signal = null) {
  let imageUrl = typeof target === 'string' ? target : null;
  let createdUrl = false;
  if (!imageUrl && typeof Blob !== 'undefined' && target instanceof Blob) {
    imageUrl = URL.createObjectURL(target);
    createdUrl = true;
  }
  if (!imageUrl) return null;

  const isSharedProvider = workerOrProvider === getSharedOcrWorker;

  const runRecognize = async () => {
    let activeWorker = null;
    try {
      // Check cancellation BEFORE resolving a worker or invoking worker.recognize()
      throwIfAborted(signal);

      activeWorker =
        typeof workerOrProvider === 'function'
          ? await workerOrProvider()
          : workerOrProvider;

      throwIfAborted(signal);

      const { data } = await activeWorker.recognize(imageUrl, {}, { text: true, blocks: true });
      return {
        text: data?.text || '',
        confidence: data?.confidence || 0,
        lines: extractLinesFromTesseractData(data),
      };
    } catch (err) {
      if (err?.name !== 'AbortError') {
        if (isSharedProvider && activeWorker) {
          // Immediately reset the failed shared worker before the next queued job runs
          await resetSharedOcrWorker(activeWorker);
        }
        if (err && typeof err === 'object') {
          err._failedWorker = activeWorker;
        }
      }
      throw err;
    } finally {
      if (createdUrl && imageUrl) {
        try { URL.revokeObjectURL(imageUrl); } catch { /* best-effort cleanup; failure is non-fatal */ }
      }
    }
  };

  // Serialize concurrent worker.recognize() calls on the singleton worker without creating a pool
  const serialized = recognizeChain.then(runRecognize, runRecognize);
  recognizeChain = serialized.catch(() => {});
  return serialized;
}

export const CRITICAL_DECLARATION_FIELDS = [
  'productName',
  'netQuantity',
  'mrp',
  'manufacturer',
  'manufactureDate',
  'consumerCare',
];

export const HIGH_CONFIDENCE_THRESHOLD = 0.80;

/**
 * Evaluates whether primary OCR extraction is sufficiently complete, confident, and
 * unambiguous to safely skip secondary contrast passes without risking missed or
 * conflicting mandatory declarations.
 * @param {Object} extractedData
 * @param {{ score?: number, wordCount?: number }} readability
 * @param {Array<{ passName: string, extractedData: Object }>} [passResults=[]]
 * @returns {{ canStop: boolean, reason: string }}
 */
export function evaluateEarlyStopEligibility(extractedData, readability = {}, passResults = []) {
  if (!extractedData || typeof extractedData !== 'object') {
    return { canStop: false, reason: 'missing_extracted_data' };
  }

  const score = Number(readability?.score || 0);
  const wordCount = Number(readability?.wordCount || 0);
  if (score < 90 || wordCount < 5) {
    return { canStop: false, reason: 'modest_readability' };
  }

  for (const fieldKey of CRITICAL_DECLARATION_FIELDS) {
    const field = extractedData[fieldKey];
    const hasVal = Boolean(field && typeof field.value === 'string' && field.value.trim().length > 0);
    if (!hasVal) {
      return { canStop: false, reason: `missing_${fieldKey}` };
    }
    if (field.status === 'NOT_DETECTED' || field.status === 'NEEDS_REVIEW') {
      return { canStop: false, reason: `status_${fieldKey}_${field.status}` };
    }
    if (field.manualVerificationRequired || field.uncertainCorrection || field.isAmbiguous) {
      return { canStop: false, reason: `uncertain_${fieldKey}` };
    }
    if (Number(field.confidence || 0) < HIGH_CONFIDENCE_THRESHOLD) {
      return { canStop: false, reason: `low_confidence_${fieldKey}` };
    }
  }

  // Ensure no non-critical extracted field carries a NEEDS_REVIEW or ambiguity flag
  for (const key of Object.keys(extractedData)) {
    const item = extractedData[key];
    if (item && typeof item === 'object') {
      if (item.status === 'NEEDS_REVIEW' || item.manualVerificationRequired || item.uncertainCorrection || item.isAmbiguous) {
        return { canStop: false, reason: `needs_review_${key}` };
      }
    }
  }

  // Check for conflicting candidate values across passes if multiple passes were evaluated
  if (Array.isArray(passResults) && passResults.length > 1) {
    for (const fieldKey of CRITICAL_DECLARATION_FIELDS) {
      const distinctValues = new Set();
      for (const p of passResults) {
        const val = p?.extractedData?.[fieldKey]?.value;
        if (val && typeof val === 'string' && val.trim().length > 0) {
          distinctValues.add(val.trim().toLowerCase().replace(/\s+/g, ' '));
        }
      }
      if (distinctValues.size > 1) {
        return { canStop: false, reason: `conflicting_${fieldKey}` };
      }
    }
  }

  return { canStop: true, reason: 'all_critical_high_confidence' };
}

/**
 * Evaluates whether a rotated orientation pass is strong enough to stop checking
 * remaining rotation angles in [90, 270, 180].
 * Delegates strictly to evaluateEarlyStopEligibility() so all 6 critical declarations,
 * confidence (>= 0.80), readability (>= 90), and zero NEEDS_REVIEW/ambiguity rules apply.
 * @param {{ score?: number, wordCount?: number }} readability
 * @param {Object} extractedData
 * @returns {boolean}
 */
export function shouldExitRotationEarly(readability = {}, extractedData = {}) {
  return evaluateEarlyStopEligibility(extractedData, readability).canStop === true;
}

const ROTATION_GATE_FIELDS = [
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

/**
 * Adaptive gate deciding whether [90, 270, 180] clockwise orientations should be
 * evaluated after the initial 0° OCR pass. Avoids skipping rotation when dense
 * sideways/upside-down text produces >= 5 noisy fragments that clear wordCount/score
 * minimums without yielding meaningful keywords or plausible declarations.
 * @param {{ score?: number, wordCount?: number, keywordCount?: number }} readability
 * @param {Object} extractedData
 * @param {string} [rawText='']
 * @returns {boolean}
 */
export function shouldAttemptRotationSearch(readability = {}, extractedData = {}, rawText = '') {
  const wordCount = Number(readability?.wordCount || 0);
  const score = Number(readability?.score || 0);
  const keywordCount = Number(readability?.keywordCount || 0);

  if (wordCount < 5 || score < 45) {
    return true;
  }

  let plausibleFieldCount = 0;
  if (extractedData && typeof extractedData === 'object') {
    for (const key of ROTATION_GATE_FIELDS) {
      const field = extractedData[key];
      const hasVal = Boolean(field && typeof field.value === 'string' && field.value.trim().length > 0);
      if (!hasVal) continue;
      if (field.manualVerificationRequired || field.status === 'NEEDS_REVIEW' || field.status === 'NOT_DETECTED') {
        continue;
      }
      const conf = Number(field.confidence || 0);
      const minConf = key === 'productName' || key === 'brand' ? 0.75 : 0.70;
      if (conf >= minConf) {
        plausibleFieldCount++;
      }
    }
  }

  const rawTokens = typeof rawText === 'string' ? rawText.trim().split(/\s+/).filter(Boolean) : [];
  const shortOrSymbolTokens = rawTokens.filter((t) => t.replace(/[^a-zA-Z0-9]/g, '').length <= 2);
  const noiseRatio = rawTokens.length > 0 ? shortOrSymbolTokens.length / rawTokens.length : 1;
  const isFragmentDominated = rawTokens.length >= 6 && noiseRatio > 0.55 && keywordCount < 2;

  if (keywordCount >= 2 || plausibleFieldCount >= 2) {
    return false;
  }
  if (plausibleFieldCount >= 1 && !isFragmentDominated && keywordCount >= 1) {
    return false;
  }
  if (plausibleFieldCount === 0 && keywordCount < 2) {
    return true;
  }
  return isFragmentDominated;
}

/**
 * OCR Engine for processing real uploaded user product images
 */
class RealImageOCRService {
  async extractText(imageFile, isDemoPreset = false, metaOverrides = null) {
    const signal = metaOverrides?.signal || null;
    throwIfAborted(signal);

    // ONLY if explicitly marked as a demo preset from Quick Test UI, return preset scenario
    if (isDemoPreset || imageFile?.isDemoPreset) {
      const filename = (metaOverrides?.fileName || imageFile?.name || '').toLowerCase();
      return this._generateDemoPreset(filename);
    }

    const baseMeta = {
      imageId: metaOverrides?.imageId || imageFile?.imageId || 'IMG-01',
      imageType: metaOverrides?.imageType || imageFile?.imageType || 'Front Label',
      fileName: metaOverrides?.fileName || imageFile?.name || imageFile?.fileName || 'label_image',
    };

    clearIdleTimer();
    activeOcrJobs++;

    try {
      let rawText = '';
      let ocrLines = [];
      let imageDimensions = { width: 0, height: 0 };
      let appliedRotation = 0;

      const isLoadableImage =
        Boolean(metaOverrides?._forceLoadable) ||
        (typeof Blob !== 'undefined' && imageFile instanceof Blob) ||
        (typeof imageFile === 'string' &&
          (imageFile.startsWith('data:') || imageFile.startsWith('blob:') || imageFile.startsWith('http')));

      if (isLoadableImage) {
        try {
          throwIfAborted(signal);
          // Pass a lazy worker resolver so queued jobs resolve the current valid worker inside recognizeChain
          const workerProvider = metaOverrides?._worker ? () => metaOverrides._worker : getSharedOcrWorker;
          throwIfAborted(signal);

          const variantSession = metaOverrides?._createSession
            ? metaOverrides._createSession(imageFile)
            : typeof metaOverrides?._generateVariants === 'function'
            ? {
                getVariants: (opts) => metaOverrides._generateVariants(imageFile, opts),
                retainOnlyOrientation: () => {},
                dispose: () => {},
              }
            : createOcrVariantSession(imageFile);

          let variantResult = null;
          try {
            metaOverrides?.onStage?.('preprocessing');
            throwIfAborted(signal);

            // 1. Browser Canvas multi-variant preprocessing + automatic orientation check
            const primaryVariants = await variantSession.getVariants({
              rotationDegrees: 0,
              variants: ['sharpenedColor'],
            });
            throwIfAborted(signal);

            if (primaryVariants.isGenerated && primaryVariants.variants.sharpenedColor) {
              const dimCheck = validateOcrInputDimensions(
                primaryVariants.dimensions?.width,
                primaryVariants.dimensions?.height
              );
              if (!dimCheck.valid) {
                console.warn('OCR_SKIPPED_INVALID_DIMENSIONS', {
                  imageId: baseMeta.imageId,
                  imageType: baseMeta.imageType,
                  origDims: primaryVariants.originalDimensions || null,
                  procDims: primaryVariants.dimensions || null,
                  crop: null,
                  ocrInputDims: primaryVariants.dimensions || null,
                  engine: 'tesseract.js_wasm',
                  executionMode: 'browser_js',
                  reason: dimCheck.reason,
                });
                imageDimensions = primaryVariants.dimensions || imageDimensions;
                variantResult = {
                  success: true,
                  rawText: '',
                  extractedData: parseRealImageDeclarations('', {
                    ...baseMeta,
                    dimensions: imageDimensions,
                    lines: [],
                  }),
                  rawOCRData: {
                    text: '',
                    lines: [],
                    dimensions: imageDimensions,
                  },
                  appliedRotation: 0,
                  skippedInvalidDimensions: true,
                  skipReason: dimCheck.reason,
                  provider: 'real_ocr',
                  isDemoData: false,
                };
              } else {
              let bestAngle = 0;
              let passesExecuted = 0;
              console.debug?.('OCR_INPUT_DIMENSIONS', {
                imageId: baseMeta.imageId,
                imageType: baseMeta.imageType,
                origDims: primaryVariants.originalDimensions || primaryVariants.dimensions,
                procDims: primaryVariants.dimensions,
                crop: null,
                ocrInputDims: primaryVariants.dimensions,
                engine: 'tesseract.js_wasm',
                executionMode: 'browser_js',
              });
              metaOverrides?.onStage?.('ocr_extraction');
              metaOverrides?.onStageUpdate?.('ocr_active');
              let bestPrimary = await recognizeTarget(workerProvider, primaryVariants.variants.sharpenedColor, signal);
              passesExecuted++;
              throwIfAborted(signal);
              let bestReadability = scoreOcrReadability(bestPrimary?.text, bestPrimary?.confidence);
              let bestDimensions = primaryVariants.dimensions;
              let bestParsedData = parseRealImageDeclarations(bestPrimary?.text || '', {
                ...baseMeta,
                dimensions: bestDimensions,
                lines: bestPrimary?.lines || [],
              });

              // If 0° yields poor/garbled/fragment-dominated text without plausible keywords or declarations,
              // auto-check [90, 270, 180] clockwise rotations
              if (shouldAttemptRotationSearch(bestReadability, bestParsedData, bestPrimary?.text || '')) {
                for (const deg of [90, 270, 180]) {
                  throwIfAborted(signal);
                  const rotVariants = await variantSession.getVariants({
                    rotationDegrees: deg,
                    variants: ['sharpenedColor'],
                  });
                  throwIfAborted(signal);
                  if (!rotVariants.isGenerated || !rotVariants.variants.sharpenedColor) continue;
                  const rotDimCheck = validateOcrInputDimensions(
                    rotVariants.dimensions?.width,
                    rotVariants.dimensions?.height
                  );
                  if (!rotDimCheck.valid) continue;

                  const rotRes = await recognizeTarget(workerProvider, rotVariants.variants.sharpenedColor, signal);
                  passesExecuted++;
                  throwIfAborted(signal);
                  const rotReadability = scoreOcrReadability(rotRes?.text, rotRes?.confidence);
                  if (
                    rotReadability.score > bestReadability.score * 1.15 &&
                    (rotReadability.wordCount >= bestReadability.wordCount + 1 ||
                      rotReadability.keywordCount >= bestReadability.keywordCount + 1)
                  ) {
                    bestAngle = deg;
                    bestPrimary = rotRes;
                    bestReadability = rotReadability;
                    bestDimensions = rotVariants.dimensions;

                    bestParsedData = parseRealImageDeclarations(rotRes?.text || '', {
                      ...baseMeta,
                      dimensions: bestDimensions,
                      lines: rotRes?.lines || [],
                    });
                    if (shouldExitRotationEarly(bestReadability, bestParsedData)) {
                      break;
                    }
                  }
                }
              }

              // Release non-winning orientation buffers immediately
              variantSession.retainOnlyOrientation?.(bestAngle);

              appliedRotation = bestAngle;
              imageDimensions = bestDimensions;

              const passes = [
                {
                  passName: 'sharpenedColor',
                  res: bestPrimary,
                },
              ];

              // Reuse already-parsed primary pass data before launching complementary local-contrast passes
              const primaryParsedData = bestParsedData;
              const earlyStop = evaluateEarlyStopEligibility(
                primaryParsedData,
                bestReadability,
                [{ passName: 'sharpenedColor', extractedData: primaryParsedData }]
              );

              let extractedData;
              if (earlyStop.canStop) {
                metaOverrides?.onStage?.('declaration_detection');
                metaOverrides?.onStageUpdate?.('ocr_done');
                metaOverrides?.onStageUpdate?.('parsing_done');
                extractedData = primaryParsedData;
                metaOverrides?.onStageUpdate?.('scoring_done');
              } else {
                throwIfAborted(signal);
                // 2. Generate localContrastMax on demand using the winning orientation's sharpened buffer
                const maxVariants = await variantSession.getVariants({
                  rotationDegrees: bestAngle,
                  variants: ['localContrastMax'],
                });
                throwIfAborted(signal);

                if (maxVariants.variants?.localContrastMax) {
                  const maxRes = await recognizeTarget(workerProvider, maxVariants.variants.localContrastMax, signal);
                  if (maxRes) {
                    passesExecuted++;
                    passes.push({ passName: 'localContrastMax', res: maxRes });
                  }
                  throwIfAborted(signal);
                }

                metaOverrides?.onStage?.('declaration_detection');
                metaOverrides?.onStageUpdate?.('ocr_done');

                const prelimParsed = passes.map((p) => ({
                  passName: p.passName,
                  extractedData:
                    p.passName === 'sharpenedColor'
                      ? primaryParsedData
                      : parseRealImageDeclarations(p.res?.text || '', {
                          ...baseMeta,
                          dimensions: imageDimensions,
                          lines: p.res?.lines || [],
                        }),
                }));
                const prelimMerged = mergePassExtractions(prelimParsed);
                metaOverrides?.onStageUpdate?.('parsing_done');

                // Lazily generate & run inverted white-on-color/dark pass ONLY when fallback condition requires it
                const missingImportant =
                  !prelimMerged.productName?.value ||
                  !prelimMerged.mrp?.value ||
                  !prelimMerged.netQuantity?.value ||
                  !prelimMerged.manufacturer?.value ||
                  !prelimMerged.manufactureDate?.value ||
                  !prelimMerged.consumerCare?.value;

                if (missingImportant || bestReadability.score < 90) {
                  throwIfAborted(signal);
                  const invVariants = await variantSession.getVariants({
                    rotationDegrees: bestAngle,
                    variants: ['localContrastInv'],
                  });
                  throwIfAborted(signal);
                  if (invVariants.variants?.localContrastInv) {
                    const invRes = await recognizeTarget(workerProvider, invVariants.variants.localContrastInv, signal);
                    if (invRes) {
                      passesExecuted++;
                      passes.push({ passName: 'localContrastInv', res: invRes });
                    }
                    throwIfAborted(signal);
                  }
                }

                const finalParsedPasses = passes.map((p) => ({
                  passName: p.passName,
                  extractedData:
                    p.passName === 'sharpenedColor'
                      ? primaryParsedData
                      : parseRealImageDeclarations(p.res?.text || '', {
                          ...baseMeta,
                          dimensions: imageDimensions,
                          lines: p.res?.lines || [],
                        }),
                }));

                extractedData = mergePassExtractions(finalParsedPasses);
                metaOverrides?.onStageUpdate?.('scoring_done');
              }

              throwIfAborted(signal);

              // Map any rotated bounding boxes back onto the original uploaded image orientation
              if (appliedRotation !== 0) {
                Object.keys(extractedData).forEach((k) => {
                  if (extractedData[k] && typeof extractedData[k] === 'object' && extractedData[k].boundingBox) {
                    const unrotated = rotateNormalizedBox(extractedData[k].boundingBox, appliedRotation);
                    extractedData[k] = {
                      ...extractedData[k],
                      boundingBox: unrotated,
                      imageRegion: unrotated,
                    };
                  }
                });
              }

              rawText = combineUniqueRawText(passes.map((p) => p.res?.text || ''));
              ocrLines = passes.flatMap((p) => p.res?.lines || []);
              extractedData.rawOCRText = rawText;

              variantResult = {
                success: true,
                rawText,
                extractedData,
                rawOCRData: {
                  text: rawText,
                  lines: ocrLines,
                  dimensions: imageDimensions,
                },
                appliedRotation,
                isSharpened: true,
                earlyStopped: earlyStop.canStop,
                earlyStopReason: earlyStop.reason,
                passesExecuted,
                provider: 'real_ocr',
                isDemoData: false,
              };
              }
            }
          } finally {
            variantSession.dispose();
          }

          if (variantResult) {
            return variantResult;
          }

          throwIfAborted(signal);

          // Fallback single-pass OCR when Canvas variant generation is unavailable
          let imageUrl = typeof imageFile === 'string' ? imageFile : URL.createObjectURL(imageFile);
          if (typeof Image !== 'undefined') {
            try {
              await new Promise((resolve) => {
                const img = new Image();
                img.onload = () => {
                  imageDimensions = { width: img.naturalWidth || img.width || 0, height: img.naturalHeight || img.height || 0 };
                  resolve();
                };
                img.onerror = () => resolve();
                img.src = imageUrl;
              });
            } catch { /* best-effort cleanup; failure is non-fatal */ }
          }
          throwIfAborted(signal);
          const singleDimValid =
            typeof Image === 'undefined' ||
            imageDimensions.width === 0 && imageDimensions.height === 0 ||
            validateOcrInputDimensions(imageDimensions.width, imageDimensions.height).valid;
          const singleRes = singleDimValid ? await recognizeTarget(workerProvider, imageUrl, signal) : null;
          if (!singleDimValid) {
            console.warn('OCR_SKIPPED_INVALID_DIMENSIONS', {
              imageId: baseMeta.imageId,
              imageType: baseMeta.imageType,
              origDims: imageDimensions,
              procDims: imageDimensions,
              crop: null,
              ocrInputDims: imageDimensions,
              engine: 'tesseract.js_wasm',
              executionMode: 'browser_js_fallback',
            });
          }
          if (typeof imageFile !== 'string' && imageUrl.startsWith('blob:')) {
            URL.revokeObjectURL(imageUrl);
          }
          throwIfAborted(signal);
          rawText = singleRes?.text || '';
          ocrLines = singleRes?.lines || [];
        } catch (tessErr) {
          if (tessErr?.name === 'AbortError') {
            // Intentional cancellation: do NOT reset a healthy shared worker
            throw tessErr;
          }
          console.warn('Tesseract OCR engine fallback:', tessErr.message);
          await resetSharedOcrWorker(tessErr?._failedWorker || null);
        }
      }

      throwIfAborted(signal);

      const imageMeta = {
        ...baseMeta,
        dimensions: imageDimensions,
        lines: ocrLines,
      };
      const extractedData = parseRealImageDeclarations(rawText, imageMeta);

      return {
        success: true,
        rawText,
        extractedData,
        rawOCRData: {
          text: rawText,
          lines: ocrLines,
          dimensions: imageDimensions,
        },
        appliedRotation,
        provider: 'real_ocr',
        isDemoData: false,
      };
    } catch (err) {
      if (err?.name === 'AbortError') {
        throw err;
      }
      console.error('Real OCR processing error:', err);
      return {
        success: true,
        rawText: '',
        extractedData: parseRealImageDeclarations('', baseMeta),
        provider: 'real_ocr',
        isDemoData: false,
        error: err.message,
      };
    } finally {
      activeOcrJobs = Math.max(0, activeOcrJobs - 1);
      if (activeOcrJobs === 0 && sharedTesseractWorker) {
        scheduleIdleTermination();
      }
    }
  }

  _generateDemoPreset(filename) {
    if (filename.includes('soap') || filename.includes('freshglow')) {
      return {
        success: true,
        rawText: 'FreshGlow Beauty Soap\nNet Vol: 100g\nMRP Rs. 45/-\n(Incl. of all taxes)\nBatch No: B-204',
        extractedData: {
          productName: { value: 'FreshGlow Beauty Soap', confidence: 0.95 },
          netQuantity: { value: '100 g', confidence: 0.96 },
          mrp: { value: '₹45', confidence: 0.98 },
          manufacturer: { value: null, confidence: 0.0 },
          manufactureDate: { value: null, confidence: 0.0 },
          expiryDate: { value: null, confidence: 0.0 },
          consumerCare: { value: null, confidence: 0.0 },
          countryOfOrigin: { value: null, confidence: 0.0 },
          unitSalePrice: { value: '₹0.45 per g', confidence: 0.90 },
        },
        provider: 'demo_preset',
        isDemoData: true,
      };
    }

    if (filename.includes('oil') || filename.includes('sunpure')) {
      return {
        success: true,
        rawText: 'SunPure Refined Sunflower Oil\n1 Litre | MRP: ₹185 (Incl. of taxes)\nMfd. by SunPure Agro Industries, Rajkot\nMfg Date: 07/2026\nExpiry: 06/2027\nCare: 0281-223344\nCountry: India',
        extractedData: {
          productName: { value: 'SunPure Refined Sunflower Oil', confidence: 0.92 },
          netQuantity: { value: '1 L', confidence: 0.95 },
          mrp: { value: '₹185', confidence: 0.70 },
          manufacturer: { value: 'SunPure Agro Industries, Rajkot', confidence: 0.72 },
          manufactureDate: { value: '07/2026', confidence: 0.74 },
          expiryDate: { value: '06/2027', confidence: 0.70 },
          consumerCare: { value: '0281-223344', confidence: 0.65 },
          countryOfOrigin: { value: 'India', confidence: 0.90 },
          unitSalePrice: { value: '₹185.00 per L', confidence: 0.88 },
        },
        provider: 'demo_preset',
        isDemoData: true,
      };
    }

    return {
      success: true,
      rawText: 'ABC PREMIUM RICE\nNet Wt: 1 Kg\nMRP: ₹120 (Incl. of all taxes)\nMfd. by: ABC Foods Pvt. Ltd., Plot 14, Industrial Area, Bhopal, MP - 462001\nMfg Date: 06/2026 | Best Before: 05/2028\nConsumer Care: 1800-123-4567 | care@abcfoods.com\nUSP: ₹120.00 per kg\nCountry of Origin: India',
      extractedData: {
        productName: { value: 'ABC Premium Rice', confidence: 0.97 },
        netQuantity: { value: '1 kg', confidence: 0.98 },
        mrp: { value: '₹120', confidence: 0.99 },
        manufacturer: { value: 'ABC Foods Pvt. Ltd., Plot 14, Industrial Area, Bhopal, MP - 462001', confidence: 0.95 },
        manufactureDate: { value: '06/2026', confidence: 0.94 },
        expiryDate: { value: '05/2028', confidence: 0.93 },
        consumerCare: { value: '1800-123-4567 | care@abcfoods.com', confidence: 0.92 },
        countryOfOrigin: { value: 'India', confidence: 0.98 },
        unitSalePrice: { value: '₹120.00 per kg', confidence: 0.96 },
      },
      provider: 'demo_preset',
      isDemoData: true,
    };
  }
}

export const ocrService = new RealImageOCRService();

/**
 * Image processing pipeline for OCR extraction
 * @param {File|Blob|string} imageFile
 * @param {Function} onProgress
 * @param {boolean} isDemoPreset - Set true ONLY when user selects a Quick Test demo preset
 */
export async function processImage(imageFile, onProgress, isDemoPreset = false, imageMeta = null) {
  const steps = [
    'Image Quality Check',
    'OCR Text Extraction',
    'Declaration Detection',
    'Confidence Scoring',
    'Normalization & Compliance Prep',
  ];

  const updateStep = (index, status) => {
    if (onProgress) onProgress({ stepIndex: index, stepName: steps[index], status, totalSteps: steps.length });
  };

  try {
    throwIfAborted(imageMeta?.signal);

    // Step 0: Real input & format validation
    updateStep(0, 'active');
    const isBlob = typeof Blob !== 'undefined' && imageFile instanceof Blob;
    const isUrl = typeof imageFile === 'string' && (imageFile.startsWith('data:') || imageFile.startsWith('blob:') || imageFile.startsWith('http'));
    if (!isBlob && !isUrl && !isDemoPreset) {
      throw new Error('Invalid image file or format provided');
    }
    updateStep(0, 'done');

    // Step 1: OCR Text Extraction
    updateStep(1, 'active');

    const stageBridge = (stage) => {
      if (stage === 'ocr_done') {
        updateStep(1, 'done');
        updateStep(2, 'active');
      } else if (stage === 'parsing_done') {
        updateStep(2, 'done');
        updateStep(3, 'active');
      } else if (stage === 'scoring_done') {
        updateStep(3, 'done');
        updateStep(4, 'active');
      }
    };

    const enhancedMeta = {
      ...(imageMeta || {}),
      onStageUpdate: (stg) => {
        stageBridge(stg);
        if (imageMeta?.onStageUpdate) imageMeta.onStageUpdate(stg);
      },
    };

    const result = await ocrService.extractText(imageFile, isDemoPreset, enhancedMeta);
    throwIfAborted(imageMeta?.signal);

    // Complete all pipeline stages upon successful return
    updateStep(1, 'done');
    updateStep(2, 'done');
    updateStep(3, 'done');
    updateStep(4, 'done');

    return result;
  } catch (err) {
    if (err?.name === 'AbortError') {
      throw err;
    }
    throw new Error(`OCR Processing failed: ${err.message}`);
  }
}
