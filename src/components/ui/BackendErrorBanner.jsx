import { useNavigate } from 'react-router-dom';
import { AlertCircle, LogIn, RefreshCw, ShieldAlert } from 'lucide-react';
import Button from './Button';
import { useAuth } from '../../contexts/AuthContext';

/**
 * Unified backend API error card with accurate handling for 401 auth,
 * 403 RBAC/ownership, 5xx server errors, and network failures.
 */
export default function BackendErrorBanner({ error, onRetry }) {
  const navigate = useNavigate();
  const { logout } = useAuth();

  if (!error) return null;

  const isAuth = error.kind === 'auth';
  const isForbidden = error.kind === 'forbidden';
  const Icon = isAuth || isForbidden ? ShieldAlert : AlertCircle;

  return (
    <div className="card p-6 border-red-200 dark:border-red-800/60 bg-red-50/70 dark:bg-red-950/30 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
      <div className="flex items-start gap-3">
        <Icon className="w-5 h-5 text-red-600 dark:text-red-400 flex-shrink-0 mt-0.5" />
        <div>
          <h3 className="text-sm font-bold text-red-700 dark:text-red-300">
            {error.title || 'SQLite Backend Error'}
          </h3>
          <p className="text-xs text-[var(--text-secondary)] mt-1">{error.message}</p>
        </div>
      </div>

      <div className="flex items-center gap-2 flex-shrink-0">
        {isAuth ? (
          <Button
            variant="primary"
            size="sm"
            icon={LogIn}
            onClick={async () => {
              await logout();
              navigate('/login');
            }}
          >
            Sign In Again
          </Button>
        ) : !isForbidden && typeof onRetry === 'function' ? (
          <Button variant="secondary" size="sm" icon={RefreshCw} onClick={onRetry}>
            Retry
          </Button>
        ) : null}
      </div>
    </div>
  );
}
