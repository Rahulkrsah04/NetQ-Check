// ============================================================
// NetQ Check — Authentication & Role-Based Access Service
// Abstracted Auth service supporting Inspectors, Supervisors & Admins
// ============================================================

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
 * Authenticate user by email & password or demo credentials
 */
export async function loginUser(email, password, rememberMe = true, roleOverride = null) {
  if (!email || !password) throw new Error('Please provide email and password');
  if (password.length < 6) throw new Error('Password must be at least 6 characters');

  // Match demo user or create session with role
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

  const storage = rememberMe ? localStorage : sessionStorage;
  storage.setItem(AUTH_STORAGE_KEY, JSON.stringify(user));
  return user;
}

/**
 * Log out user session
 */
export function logoutUser() {
  localStorage.removeItem(AUTH_STORAGE_KEY);
  sessionStorage.removeItem(AUTH_STORAGE_KEY);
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
