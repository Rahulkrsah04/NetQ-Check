import { createContext, useContext, useState, useEffect } from 'react';
import {
  getCurrentUser,
  fetchServerSession,
  loginUser,
  loginWithDemoRole,
  registerInspectorUser,
  switchServerRole,
  logoutUser,
  hasRole,
  canSwitchRole,
  validateRoleSwitch,
  getPermittedTargetRoles,
  DEMO_USERS,
  ROLES,
} from '../services/auth/authService';
import { recordAuditLog } from '../services/audit/auditService';
import toast from 'react-hot-toast';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [demoAuthEnabled, setDemoAuthEnabled] = useState(true);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const session = await fetchServerSession();
        if (!active) return;
        setDemoAuthEnabled(Boolean(session?.demoAuthEnabled));
        if (session?.authenticated && session.user) {
          setUser(session.user);
        } else {
          setUser(null);
        }
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const login = async (email, password, remember = true, roleOverride = null) => {
    const authenticated = await loginUser(email, password, remember, roleOverride);
    setUser(authenticated);
    recordAuditLog('LOGIN', 'USER', authenticated.uid, { email: authenticated.email, role: authenticated.role }, authenticated);
    return authenticated;
  };

  const loginDemo = async (role = ROLES.INSPECTOR, remember = true) => {
    const authenticated = await loginWithDemoRole(role, remember);
    setUser(authenticated);
    recordAuditLog('LOGIN', 'USER', authenticated.uid, { email: authenticated.email, role: authenticated.role, mode: 'demo' }, authenticated);
    return authenticated;
  };

  const register = async (email, password, name) => {
    const newUser = await registerInspectorUser(email, password, name, true);
    setUser(newUser);
    recordAuditLog('REGISTER', 'USER', newUser.uid, { email: newUser.email, role: newUser.role }, newUser);
    return newUser;
  };

  const switchRole = async (newRole) => {
    if (!user) return false;
    const validation = validateRoleSwitch(user, newRole);
    if (!validation.allowed) {
      console.warn(`[NetQ RBAC Guard] Role switch rejected: ${validation.reason}`);
      toast.error(validation.reason);
      return false;
    }
    try {
      const updated = await switchServerRole(newRole);
      setUser(updated);
      recordAuditLog('ROLE_SWITCHED', 'USER', user.uid, { previousRole: user.role, newRole }, updated);
      toast.success(`Active authority role switched to ${newRole}`);
      return true;
    } catch (err) {
      toast.error(err.message || 'Role switch rejected by server.');
      return false;
    }
  };

  const logout = () => {
    if (user) {
      recordAuditLog('LOGOUT', 'USER', user.uid, { email: user.email }, user);
    }
    logoutUser();
    setUser(null);
  };

  const checkRole = (roles) => hasRole(user, roles);

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        demoAuthEnabled,
        login,
        loginDemo,
        register,
        logout,
        switchRole,
        checkRole,
        canSwitchRole: () => canSwitchRole(user),
        getPermittedTargetRoles: () => getPermittedTargetRoles(user),
        demoUsers: DEMO_USERS,
        ROLES,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
