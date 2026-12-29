// ============================================================
// NetQ Check — Authentication & Role-Based Access Service
// Server-backed session/token authentication + client RBAC guards
// ============================================================

import {
  AUTH_INVALIDATED_EVENT,
  buildAuthedFetchOptions,
  clearSessionToken,
  notifyAuthInvalidated,
  resolveBackendBaseUrl,
  setSessionToken,
} from './sessionToken.js';

export const ROLES = {
  INSPECTOR: 'INSPECTOR',
  SUPERVISOR: 'SUPERVISOR',
  ADMIN: 'ADMIN',
};

export const DEMO_USERS = [
  {
    uid: 'USR-INSP-01',
    email: 'inspector@netqcheck.gov.in',
    displayName: 'Raj Kumar',
    role: ROLES.INSPECTOR,
    designation: 'Legal Metrology Inspector',
    organization: 'Department of Consumer Affairs (Delhi Zone)',
    badgeNumber: 'LMI-DL-2024-88',
  },
  {
    uid: 'USR-SUP-01',
    email: 'supervisor@netqcheck.gov.in',
    displayName: 'Priya Sharma',
    role: ROLES.SUPERVISOR,
    designation: 'Senior Enforcement Officer',
    organization: 'Legal Metrology Enforcement Division',
    badgeNumber: 'SEO-DL-2022-14',
  },
  {
    uid: 'USR-ADM-01',
    email: 'admin@netqcheck.gov.in',
    displayName: 'Anil Mehta',
    role: ROLES.ADMIN,
    designation: 'System Administrator',
    organization: 'National Informatics & Compliance Hub',
    badgeNumber: 'ADM-HQ-2021-01',
  },
];

const AUTH_STORAGE_KEY = 'netq_auth_user_v4';

function isBrowserHttpRuntime() {
  return (
    typeof window !== 'undefined' &&
    window.location &&
    (window.location.protocol === 'http:' || window.location.protocol === 'https:')
  );
}

function clearStoredUser() {
  try {
    if (typeof localStorage !== 'undefined') localStorage.removeItem(AUTH_STORAGE_KEY);
    if (typeof sessionStorage !== 'undefined') sessionStorage.removeItem(AUTH_STORAGE_KEY);
  } catch {
    // ignore storage access errors
  }
}

export function clearClientSession(detail = null) {
  clearStoredUser();
  clearSessionToken();
  if (detail) {
    notifyAuthInvalidated(detail);
  }
}

export { AUTH_INVALIDATED_EVENT };

function saveSessionUser(user, rememberMe = true, token = null) {
  clearStoredUser();
  if (user) {
    const storage = rememberMe ? localStorage : sessionStorage;
    storage.setItem(AUTH_STORAGE_KEY, JSON.stringify(user));
  }
  if (token) {
    setSessionToken(token, rememberMe);
  }
}

async function postAuthJson(endpoint, body, fetchImpl = fetch) {
  const baseUrl = resolveBackendBaseUrl(
    typeof import.meta !== 'undefined' ? import.meta.env?.VITE_PYTHON_BACKEND_URL : ''
  );
  let response;
  try {
    response = await fetchImpl(
      `${baseUrl}${endpoint}`,
      buildAuthedFetchOptions({
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
    );
  } catch {
    throw new Error('Authentication server is unreachable. Please ensure the NetQ backend is running.');
  }

  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }

  if (!response.ok || !data?.success) {
    throw new Error(data?.error || `Authentication failed (HTTP ${response.status}).`);
  }
  return data;
}

/**
 * Get currently authenticated user from session/storage
 */
export function getCurrentUser() {
  try {
    const saved = localStorage.getItem(AUTH_STORAGE_KEY) || sessionStorage.getItem(AUTH_STORAGE_KEY);
    if (saved) return JSON.parse(saved);
  } catch (err) {
    console.error('Failed to parse saved auth session', err);
  }
  return null;
}

/**
 * Verify current browser session with Python backend (/api/auth/me).
 * Never trusts stale browser localStorage in HTTP runtime when server check fails.
 */
export async function fetchServerSession(fetchImpl = fetch) {
  if (!isBrowserHttpRuntime()) {
    return { authenticated: Boolean(getCurrentUser()), user: getCurrentUser(), demoAuthEnabled: true, backendReachable: true };
  }
  const baseUrl = resolveBackendBaseUrl(
    typeof import.meta !== 'undefined' ? import.meta.env?.VITE_PYTHON_BACKEND_URL : ''
  );
  try {
    const response = await fetchImpl(
      `${baseUrl}/api/auth/me`,
      buildAuthedFetchOptions({ method: 'GET' })
    );
    let data = null;
    try {
      data = await response.json();
    } catch {
      data = null;
    }

    if (!response.ok) {
      if (response.status === 401 || response.status === 403) {
        clearClientSession();
      }
      return {
        authenticated: false,
        user: null,
        demoAuthEnabled: Boolean(data?.demoAuthEnabled),
        ephemeralStorage: Boolean(data?.ephemeralStorage),
        backendReachable: response.status < 500,
        status: response.status,
        error: data?.error || `Authentication check failed (HTTP ${response.status}).`,
      };
    }

    if (data?.authenticated && data?.user) {
      const remember = Boolean(localStorage.getItem(AUTH_STORAGE_KEY)) || !sessionStorage.getItem(AUTH_STORAGE_KEY);
      saveSessionUser(data.user, remember, null);
      return { ...data, backendReachable: true };
    }

    clearClientSession();
    return {
      authenticated: false,
      user: null,
      demoAuthEnabled: Boolean(data?.demoAuthEnabled),
      ephemeralStorage: Boolean(data?.ephemeralStorage),
      backendReachable: true,
    };
  } catch (err) {
    return {
      authenticated: false,
      user: null,
      demoAuthEnabled: false,
      backendReachable: false,
      error: err?.message || 'Unable to verify session with backend server.',
    };
  }
}

/**
 * Authenticate user by email & password against server SQLite store (browser)
 * or synchronous test fixture (Node.js unit test environment).
 */
export async function loginUser(email, password, rememberMe = true, roleOverride = null) {
  if (!email || !password) throw new Error('Please provide email and password');
  if (password.length < 6) throw new Error('Password must be at least 6 characters');

  if (isBrowserHttpRuntime()) {
    const data = await postAuthJson('/api/auth/login', {
      email: email.trim().toLowerCase(),
      password,
      ...(roleOverride ? { role: roleOverride } : {}),
    });
    saveSessionUser(data.user, rememberMe, data.token);
    return data.user;
  }

  // Offline unit-test compatibility branch (Node.js without window)
  const cleanEmail = email.trim().toLowerCase();
  const matchedDemo = DEMO_USERS.find(u => u.email.toLowerCase() === cleanEmail);

  const role = roleOverride || (matchedDemo ? matchedDemo.role : ROLES.INSPECTOR);

  const user = matchedDemo ? { ...matchedDemo, ...(roleOverride ? { role: roleOverride } : {}) } : {
    uid: `USR-${Date.now()}`,
    email: cleanEmail,
    displayName: cleanEmail.split('@')[0].replace('.', ' '),
    role: role,
    designation: role === ROLES.ADMIN ? 'System Administrator' : role === ROLES.SUPERVISOR ? 'Senior Enforcement Officer' : 'Legal Metrology Inspector',
    organization: role === ROLES.ADMIN ? 'National Informatics & Compliance Hub' : role === ROLES.SUPERVISOR ? 'Legal Metrology Enforcement Division' : 'Legal Metrology Inspection Division',
    badgeNumber: `LMI-${Math.floor(Math.random() * 9000 + 1000)}`,
  };

  saveSessionUser(user, rememberMe, null);
  return user;
}

/**
 * Sign in via server-side academic demo login endpoint (/api/auth/demo-login).
 */
export async function loginWithDemoRole(role = ROLES.INSPECTOR, rememberMe = true) {
  const data = await postAuthJson('/api/auth/demo-login', { role });
  saveSessionUser(data.user, rememberMe, data.token);
  return data.user;
}

/**
 * Register a new field inspector account cleanly via POST /api/auth/register.
 */
export async function registerInspectorUser(email, password, name, rememberMe = true) {
  if (!email || !password) throw new Error('Please provide email and password');
  if (password.length < 6) throw new Error('Password must be at least 6 characters');

  if (isBrowserHttpRuntime()) {
    const data = await postAuthJson('/api/auth/register', {
      email: email.trim().toLowerCase(),
      password,
      name: (name || '').trim(),
    });
    saveSessionUser(data.user, rememberMe, data.token);
    return data.user;
  }

  return loginUser(email, password, rememberMe, ROLES.INSPECTOR);
}

/**
 * Switch active role on the server (validates privilege hierarchy server-side).
 */
export async function switchServerRole(targetRole) {
  const data = await postAuthJson('/api/auth/switch-role', { role: targetRole });
  const remember = Boolean(localStorage.getItem(AUTH_STORAGE_KEY)) || !sessionStorage.getItem(AUTH_STORAGE_KEY);
  saveSessionUser(data.user, remember, data.token);
  return data.user;
}

/**
 * Log out user session (both server cookie/token revocation and local storage)
 */
export function logoutUser() {
  if (isBrowserHttpRuntime()) {
    const baseUrl = resolveBackendBaseUrl(
      typeof import.meta !== 'undefined' ? import.meta.env?.VITE_PYTHON_BACKEND_URL : ''
    );
    fetch(`${baseUrl}/api/auth/logout`, buildAuthedFetchOptions({ method: 'POST' })).catch(() => {});
  }
  clearClientSession();
}

/**
 * Check if user has required role
 * @param {Object} user
 * @param {string|Array<string>} requiredRoles
 */
export function hasRole(user, requiredRoles) {
  if (!user || !user.role) return false;
  if (user.role === ROLES.ADMIN) return true; // Admin has all permissions
  if (Array.isArray(requiredRoles)) {
    return requiredRoles.includes(user.role);
  }
  return user.role === requiredRoles;
}

/**
 * Returns permitted role transition targets based on current authority level:
 * - INSPECTOR -> INSPECTOR only
 * - SUPERVISOR -> INSPECTOR or SUPERVISOR
 * - ADMIN -> INSPECTOR, SUPERVISOR, or ADMIN
 * @param {Object} currentUser
 * @returns {Array<string>}
 */
export function getPermittedTargetRoles(currentUser) {
  if (!currentUser || !currentUser.role) return [];
  switch (currentUser.role) {
    case ROLES.ADMIN:
      return [ROLES.ADMIN, ROLES.SUPERVISOR, ROLES.INSPECTOR];
    case ROLES.SUPERVISOR:
      return [ROLES.SUPERVISOR, ROLES.INSPECTOR];
    case ROLES.INSPECTOR:
      return [ROLES.INSPECTOR];
    default:
      return [];
  }
}

/**
 * Checks whether current user is permitted to switch roles dynamically in Settings.
 * Only ADMIN (delegating to SUPERVISOR/INSPECTOR) and SUPERVISOR (delegating to INSPECTOR)
 * are permitted. Ordinary field INSPECTORs cannot self-elevate.
 * Note: Client-side RBAC protects application UI navigation. Authoritative production security
 * strictly requires backend session token and server-side authorization checks.
 */
export function canSwitchRole(user) {
  if (!user || !user.role) return false;
  return user.role === ROLES.ADMIN || user.role === ROLES.SUPERVISOR;
}

/**
 * Validates role switch authorization according to strict demo policy:
 * - INSPECTOR -> INSPECTOR only
 * - SUPERVISOR -> INSPECTOR or SUPERVISOR (cannot elevate to ADMIN)
 * - ADMIN -> INSPECTOR, SUPERVISOR, or ADMIN
 * Returns { allowed: boolean, reason?: string }
 */
export function validateRoleSwitch(currentUser, targetRole) {
  if (!currentUser || !currentUser.role) {
    return { allowed: false, reason: 'No active authenticated session.' };
  }
  if (!Object.values(ROLES).includes(targetRole)) {
    return { allowed: false, reason: `Invalid target role: ${targetRole}` };
  }

  // 1. INSPECTOR cannot elevate to SUPERVISOR or ADMIN
  if (currentUser.role === ROLES.INSPECTOR && targetRole !== ROLES.INSPECTOR) {
    return { allowed: false, reason: 'Unauthorized: Field inspectors cannot elevate session privileges.' };
  }

  // 2. SUPERVISOR cannot elevate to ADMIN
  if (currentUser.role === ROLES.SUPERVISOR && targetRole === ROLES.ADMIN) {
    return { allowed: false, reason: 'Unauthorized: Supervisors cannot elevate to administrative status.' };
  }

  // 3. Verify against permitted target roles
  const permitted = getPermittedTargetRoles(currentUser);
  if (!permitted.includes(targetRole)) {
    return { allowed: false, reason: `Unauthorized role transition from ${currentUser.role} to ${targetRole}.` };
  }

  return { allowed: true };
}
