// ============================================================
// NetQ Check — Shared Backend URL & Session Token Helpers
// Zero dependencies to prevent circular imports across services.
// ============================================================

const TOKEN_STORAGE_KEY = 'netq_auth_token_v1';
export const AUTH_INVALIDATED_EVENT = 'netq-auth-invalidated';
let memoryToken = null;

export function notifyAuthInvalidated(detail = {}) {
  clearSessionToken();
  if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
    try {
      window.dispatchEvent(new CustomEvent(AUTH_INVALIDATED_EVENT, { detail }));
    } catch {
      // ignore event dispatch errors in restricted environments
    }
  }
}

/**
 * Resolve backend base URL cleanly across all environments:
 *  - Explicit Vite env override always wins
 *  - Browser HTTP/HTTPS origins use same-origin ('') so Vite proxy (dev/preview)
 *    and single-service Flask/Render HTTPS work without localhost hardcoding
 *  - Non-browser Node.js unit tests fall back to http://127.0.0.1:5001
 */
export function resolveBackendBaseUrl(envOverride = '') {
  if (envOverride && typeof envOverride === 'string' && envOverride.trim()) {
    return envOverride.trim().replace(/\/+$/, '');
  }
  const isBrowserHttp =
    typeof window !== 'undefined' &&
    window.location &&
    (window.location.protocol === 'http:' || window.location.protocol === 'https:');
  return isBrowserHttp ? '' : 'http://127.0.0.1:5001';
}

export function getSessionToken() {
  if (memoryToken) return memoryToken;
  try {
    const stored =
      (typeof localStorage !== 'undefined' && localStorage.getItem(TOKEN_STORAGE_KEY)) ||
      (typeof sessionStorage !== 'undefined' && sessionStorage.getItem(TOKEN_STORAGE_KEY));
    if (stored) {
      memoryToken = stored;
      return stored;
    }
  } catch {
    // ignore storage access restrictions
  }
  return null;
}

export function setSessionToken(token, rememberMe = true) {
  memoryToken = token || null;
  try {
    if (typeof localStorage !== 'undefined') localStorage.removeItem(TOKEN_STORAGE_KEY);
    if (typeof sessionStorage !== 'undefined') sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    if (!token) return;
    const storage = rememberMe ? localStorage : sessionStorage;
    if (storage && typeof storage.setItem === 'function') {
      storage.setItem(TOKEN_STORAGE_KEY, token);
    }
  } catch {
    // ignore storage quota errors
  }
}

export function clearSessionToken() {
  memoryToken = null;
  try {
    if (typeof localStorage !== 'undefined') localStorage.removeItem(TOKEN_STORAGE_KEY);
    if (typeof sessionStorage !== 'undefined') sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // ignore
  }
}

export function buildAuthHeaders(extraHeaders = {}) {
  const headers = { ...extraHeaders };
  const token = getSessionToken();
  if (token && !headers.Authorization && !headers.authorization) {
    headers.Authorization = `Bearer ${token}`;
  }
  return headers;
}

export function buildAuthedFetchOptions(options = {}) {
  const next = { ...options };
  const headers = buildAuthHeaders(options.headers || {});
  if (Object.keys(headers).length > 0) {
    next.headers = headers;
  }
  if (typeof window !== 'undefined' && next.credentials === undefined) {
    next.credentials = 'include';
  }
  return next;
}
