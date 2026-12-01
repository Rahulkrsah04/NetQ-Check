// ============================================================
// NetQ Check — Role-Based Protected Route Component
// Guards pages based on authentication state and user roles (INSPECTOR, SUPERVISOR, ADMIN)
// ============================================================

import React from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { ShieldAlert } from 'lucide-react';

export default function ProtectedRoute({ children, allowedRoles }) {
  const { user, loading, checkRole } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[var(--bg-main)]">
        <div className="text-center p-8">
          <div className="w-12 h-12 border-4 border-[#0F766E] border-t-transparent rounded-full animate-spin mx-auto mb-4"></div>
          <p className="text-[var(--text-secondary)] font-medium">Verifying Inspection Platform Session...</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  if (allowedRoles && allowedRoles.length > 0 && !checkRole(allowedRoles)) {
    return (
      <div className="p-8 max-w-3xl mx-auto my-12 bg-[var(--bg-card)] rounded-lg shadow-card border border-[var(--color-border)] text-center">
        <div className="inline-flex p-4 bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-800/60 text-red-700 dark:text-red-300 rounded-full mb-4">
          <ShieldAlert className="w-12 h-12" />
        </div>
        <h2 className="text-2xl font-bold text-[var(--text-primary)] mb-2">Access Restricted</h2>
        <p className="text-[var(--text-secondary)] mb-6">
          Your role (<span className="font-semibold text-[var(--text-primary)]">{user.role}</span>) does not have authorization to view this page or execute this administrative action.
        </p>
        <div className="flex justify-center gap-4">
          <a
            href="#/dashboard"
            className="btn btn-primary"
          >
            Return to Dashboard
          </a>
        </div>
      </div>
    );
  }

  return children;
}
