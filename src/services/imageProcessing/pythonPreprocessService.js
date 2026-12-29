// ============================================================
// NetQ Check — Python + OpenCV Preprocessing Client Service
// Sends an image copy to the Flask + OpenCV backend for controlled
// OCR preprocessing while preserving the original uploaded image.
// ============================================================

import { buildAuthedFetchOptions, notifyAuthInvalidated, resolveBackendBaseUrl } from '../auth/sessionToken.js';

export const DEFAULT_PYTHON_BACKEND_URL = resolveBackendBaseUrl(
  typeof import.meta !== 'undefined' ? import.meta.env?.VITE_PYTHON_PREPROCESS_URL : ''
);

export class PythonBackendError extends Error {
  constructor(message, code = 'PYTHON_BACKEND_UNAVAILABLE', status = 0) {
    super(message);
    this.name = 'PythonBackendError';
    this.code = code;
    this.status = status;
  }
}

/**
 * Checks whether the Flask + OpenCV backend is reachable.
 */
export async function checkPythonBackendHealth({ baseUrl = DEFAULT_PYTHON_BACKEND_URL, signal } = {}) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 15000);

  const onParentAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) {
      clearTimeout(timeoutId);
      const abortErr = new Error('Health check aborted');
      abortErr.name = 'AbortError';
      throw abortErr;
    }
    signal.addEventListener('abort', onParentAbort, { once: true });
  }

  try {
    const response = await fetch(
      `${baseUrl}/health`,
      buildAuthedFetchOptions({
        method: 'GET',
        signal: controller.signal,
      })
    );
    if (!response.ok) {
      throw new PythonBackendError(`Python backend health check returned HTTP ${response.status}.`, 'HEALTH_CHECK_FAILED');
    }
    return await response.json();
  } catch (err) {
    if (err?.name === 'AbortError' && signal?.aborted) {
      throw err;
    }
    if (err instanceof PythonBackendError) {
      throw err;
    }
    throw new PythonBackendError(
      `Python + OpenCV backend is unavailable${baseUrl ? ` at ${baseUrl}` : ''}. Please wait a moment and retry.`,
      'PYTHON_BACKEND_UNAVAILABLE'
    );
  } finally {
    clearTimeout(timeoutId);
    if (signal) {
      signal.removeEventListener('abort', onParentAbort);
    }
  }
}

/**
 * Sends a copy of imageFile to POST /preprocess and returns a PNG File + OpenCV metadata.
 * Throws PythonBackendError explicitly if the backend is unreachable or returns an error.
 */
export async function preprocessWithPythonBackend(
  imageFile,
  { baseUrl = DEFAULT_PYTHON_BACKEND_URL, signal } = {}
) {
  if (!imageFile) {
    throw new PythonBackendError('No image file provided for OpenCV preprocessing.', 'MISSING_IMAGE');
  }

  const formData = new FormData();
  const fileName = imageFile.name || 'label.png';
  formData.append('image', imageFile, fileName);

  let response;
  try {
    response = await fetch(
      `${baseUrl}/preprocess`,
      buildAuthedFetchOptions({
        method: 'POST',
        body: formData,
        signal,
      })
    );
  } catch (err) {
    if (err?.name === 'AbortError' || signal?.aborted) {
      const abortErr = new Error('OpenCV preprocessing aborted');
      abortErr.name = 'AbortError';
      throw abortErr;
    }
    throw new PythonBackendError(
      `Python + OpenCV backend is unavailable${baseUrl ? ` at ${baseUrl}` : ''}. Please wait a moment and retry.`,
      'PYTHON_BACKEND_UNAVAILABLE'
    );
  }

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    let code = response.status === 401 ? 'UNAUTHORIZED' : response.status === 403 ? 'FORBIDDEN' : 'PREPROCESS_FAILED';
    try {
      const payload = await response.json();
      if (payload?.error) detail = payload.error;
      if (payload?.code) code = payload.code;
    } catch { /* best-effort cleanup; failure is non-fatal */ }
    if (response.status === 401) {
      notifyAuthInvalidated({ status: 401, code, message: detail });
    }
    throw new PythonBackendError(`OpenCV preprocessing failed: ${detail}`, code, response.status);
  }

  const blob = await response.blob();
  if (!blob || blob.size === 0) {
    throw new PythonBackendError('Python + OpenCV backend returned an empty image.', 'EMPTY_RESPONSE');
  }

  const stem = fileName.replace(/\.[^.]+$/, '') || 'label';
  const processedFile = new File([blob], `opencv_${stem}.png`, { type: 'image/png' });

  const pipelineRaw = response.headers.get('X-Preprocess-Pipeline') || '';
  const metadata = {
    engine: 'python-opencv',
    opencvVersion: response.headers.get('X-OpenCV-Version') || 'unknown',
    originalWidth: Number(response.headers.get('X-Original-Width') || 0),
    originalHeight: Number(response.headers.get('X-Original-Height') || 0),
    processedWidth: Number(response.headers.get('X-Preprocess-Width') || 0),
    processedHeight: Number(response.headers.get('X-Preprocess-Height') || 0),
    resized: response.headers.get('X-Preprocess-Resized') === 'true',
    resizeMode: response.headers.get('X-Preprocess-Resize-Mode') || 'none',
    thresholdApplied: response.headers.get('X-Preprocess-Threshold-Applied') === 'true',
    pipeline: pipelineRaw ? pipelineRaw.split(',').map((s) => s.trim()).filter(Boolean) : [],
    processingTimeMs: Number(response.headers.get('X-Preprocess-Time-Ms') || 0),
  };

  return { processedFile, metadata };
}
