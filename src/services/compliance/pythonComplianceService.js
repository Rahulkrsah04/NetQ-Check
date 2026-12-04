/**
 * NetQ Check — Phase 10G Python Compliance & SQLite Persistence Service
 *
 * Connects the React frontend to:
 *   - POST /compliance/evaluate
 *   - POST /api/inspections (multipart with original image files + declarations + assessment)
 *   - GET  /api/inspections
 *   - GET  /api/inspections/:id
 *   - POST /api/migration/localstorage
 *
 * Never silently falls back to JavaScript complianceEngine.js when the Python backend fails.
 */

import { buildAuthedFetchOptions, notifyAuthInvalidated, resolveBackendBaseUrl } from '../auth/sessionToken.js';

const DEFAULT_BACKEND_URL = resolveBackendBaseUrl(
  typeof import.meta !== 'undefined' && import.meta.env ? import.meta.env.VITE_PYTHON_BACKEND_URL : ''
);

export class PythonBackendError extends Error {
  constructor(message, { status = 0, code = 'BACKEND_UNAVAILABLE', details = null } = {}) {
    super(message);
    this.name = 'PythonBackendError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function classifyBackendError(err) {
  const status = Number(err?.status || 0);
  const code = String(err?.code || '').toUpperCase();
  const message = err?.message || 'An unexpected backend error occurred.';

  if (status === 401 || code === 'UNAUTHORIZED' || code === 'SESSION_EXPIRED') {
    return {
      kind: 'auth',
      title: code === 'SESSION_EXPIRED' ? 'Session Expired' : 'Authentication Required',
      message,
      status: 401,
      code: code || 'UNAUTHORIZED',
    };
  }
  if (status === 403 || code === 'FORBIDDEN') {
    return {
      kind: 'forbidden',
      title: 'Access Restricted',
      message,
      status: 403,
      code: 'FORBIDDEN',
    };
  }
  if (status >= 500 || code === 'DATABASE_UNAVAILABLE') {
    return {
      kind: 'server',
      title: 'Backend Service Error',
      message,
      status,
      code: code || 'SERVER_ERROR',
    };
  }
  return {
    kind: 'network',
    title: 'Backend Service Unavailable',
    message,
    status,
    code: code || 'BACKEND_UNAVAILABLE',
  };
}

export function getPythonBackendUrl() {
  return DEFAULT_BACKEND_URL.replace(/\/+$/, '');
}

export function resolveBackendImageUrl(urlOrPath, baseUrl = getPythonBackendUrl()) {
  if (!urlOrPath || typeof urlOrPath !== 'string') return '';
  if (/^(https?:|blob:|data:)/i.test(urlOrPath)) return urlOrPath;
  const normalizedBase = baseUrl.replace(/\/+$/, '');
  const normalizedPath = urlOrPath.startsWith('/') ? urlOrPath : `/${urlOrPath}`;
  return `${normalizedBase}${normalizedPath}`;
}

async function parseJsonSafe(response) {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

async function requestJson(url, options = {}, fetchImpl = fetch) {
  let response;
  try {
    response = await fetchImpl(url, buildAuthedFetchOptions(options));
  } catch (networkErr) {
    throw new PythonBackendError(
      `Python backend is unreachable at ${url}. Please ensure the Flask server is running and retry.`,
      { status: 0, code: 'NETWORK_ERROR', details: networkErr?.message || String(networkErr) }
    );
  }

  const data = await parseJsonSafe(response);
  if (!response.ok) {
    const serverMessage = data?.error || data?.message || `Backend responded with HTTP ${response.status}`;
    const errorCode =
      data?.code ||
      (response.status === 401
        ? 'UNAUTHORIZED'
        : response.status === 403
          ? 'FORBIDDEN'
          : response.status === 409
            ? 'DUPLICATE_INSPECTION'
            : 'HTTP_ERROR');

    if (response.status === 401) {
      notifyAuthInvalidated({ status: 401, code: errorCode, message: serverMessage });
    }

    throw new PythonBackendError(serverMessage, {
      status: response.status,
      code: errorCode,
      details: data,
    });
  }

  if (!data || typeof data !== 'object') {
    throw new PythonBackendError('Python backend returned an empty or invalid JSON response.', {
      status: response.status,
      code: 'INVALID_RESPONSE',
    });
  }

  return data;
}

/**
 * Evaluate compliance using Python Compliance Engine (POST /compliance/evaluate).
 * Preserves originalValue, normalizedValue, confidence, evidence, sourceImageId,
 * sourceImageType, manualVerificationRequired, rejectedAsNoise, and isManualEdit.
 */
export async function evaluateComplianceWithPython(
  { declarations, productCategory = 'GENERAL_PACKAGED', ruleSetVersion, imageQualityContext } = {},
  { baseUrl = getPythonBackendUrl(), fetchImpl = fetch } = {}
) {
  if (!declarations || typeof declarations !== 'object') {
    throw new PythonBackendError('Cannot evaluate compliance without normalized declarations.', {
      status: 400,
      code: 'INVALID_INPUT',
    });
  }

  const result = await requestJson(
    `${baseUrl.replace(/\/+$/, '')}/compliance/evaluate`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        declarations,
        productCategory,
        ruleSetVersion,
        imageQualityContext,
      }),
    },
    fetchImpl
  );

  if (!result.overallStatus || typeof result.complianceScore !== 'number' || !Array.isArray(result.checks)) {
    throw new PythonBackendError('Invalid compliance evaluation schema received from Python backend.', {
      status: 502,
      code: 'INVALID_SCHEMA',
      details: result,
    });
  }

  return result;
}

/**
 * Persist complete inspection (product, scan, original image files, declarations,
 * Python compliance assessment) atomically to SQLite via POST /api/inspections.
 */
export async function persistInspectionToSQLite(
  { scan, product, images = [], declarations, assessment, actor } = {},
  { baseUrl = getPythonBackendUrl(), fetchImpl = fetch } = {}
) {
  const formData = new FormData();
  const imageMetaList = [];

  for (let idx = 0; idx < images.length; idx += 1) {
    const img = images[idx];
    if (!img) continue;
    const imageId = img.imageId || img.id || `IMG-${String(idx + 1).padStart(2, '0')}`;
    const fileBlob = img.file || img.blob || null;

    if (fileBlob instanceof Blob) {
      const fileName = img.fileName || img.name || `${imageId}.png`;
      formData.append(`image_${imageId}`, fileBlob, fileName);
    }

    imageMetaList.push({
      imageId,
      imageType: img.imageType || img.type || 'Front Label',
      fileName: img.fileName || img.name || `${imageId}.png`,
      width: img.width ?? img.originalDimensions?.width ?? null,
      height: img.height ?? img.originalDimensions?.height ?? null,
      qualityScore: img.qualityScore ?? null,
      qualityStatus: img.qualityStatus ?? null,
      appliedRotation: img.appliedRotation ?? 0,
      preprocessMeta: img.preprocessMeta || {},
    });
  }

  const metadataPayload = {
    scan,
    product,
    images: imageMetaList,
    declarations,
    assessment,
    actor,
  };

  formData.append('metadata', JSON.stringify(metadataPayload));

  const saved = await requestJson(
    `${baseUrl.replace(/\/+$/, '')}/api/inspections`,
    {
      method: 'POST',
      body: formData,
    },
    fetchImpl
  );

  const hydratedImages = (saved.images || []).map((img) => ({
    ...img,
    url: resolveBackendImageUrl(img.url, baseUrl),
  }));

  return {
    ...saved,
    images: hydratedImages,
  };
}

/**
 * Fetch inspection list from SQLite via GET /api/inspections.
 */
export async function fetchInspectionsFromSQLite(
  { search = '', category = 'ALL', status = 'ALL', limit = 200 } = {},
  { baseUrl = getPythonBackendUrl(), fetchImpl = fetch } = {}
) {
  const params = new URLSearchParams();
  if (search) params.set('search', search);
  if (category && category !== 'ALL') params.set('category', category);
  if (status && status !== 'ALL') params.set('status', status);
  if (limit) params.set('limit', String(limit));

  const query = params.toString();
  const data = await requestJson(
    `${baseUrl.replace(/\/+$/, '')}/api/inspections${query ? `?${query}` : ''}`,
    { method: 'GET' },
    fetchImpl
  );

  return data.inspections || [];
}

/**
 * Fetch full inspection detail (scan, product, images, declarations, assessment)
 * from SQLite by assessmentId or scanId via GET /api/inspections/:id.
 */
export async function fetchInspectionDetailFromSQLite(
  targetId,
  { baseUrl = getPythonBackendUrl(), fetchImpl = fetch } = {}
) {
  if (!targetId) {
    throw new PythonBackendError('Missing inspection ID.', { status: 400, code: 'INVALID_INPUT' });
  }
  const data = await requestJson(
    `${baseUrl.replace(/\/+$/, '')}/api/inspections/${encodeURIComponent(targetId)}`,
    { method: 'GET' },
    fetchImpl
  );

  return {
    ...data,
    images: (data.images || []).map((img) => ({
      ...img,
      url: resolveBackendImageUrl(img.url, baseUrl),
    })),
  };
}

/**
 * Explicitly migrate legacy localStorage scans/products/assessments to SQLite.
 * Excludes auth/users/tokens.
 */
export async function migrateLegacyScansToSQLite(
  { products = [], scans = [], assessments = [], actor = {} } = {},
  { baseUrl = getPythonBackendUrl(), fetchImpl = fetch } = {}
) {
  return requestJson(
    `${baseUrl.replace(/\/+$/, '')}/api/migration/localstorage`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ products, scans, assessments, actor }),
    },
    fetchImpl
  );
}
