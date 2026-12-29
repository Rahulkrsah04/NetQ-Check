import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Eye, EyeOff, AlertCircle, Mail, Lock, User, ArrowRight, Sparkles } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { ROLES } from '../services/auth/authService';
import Button from '../components/ui/Button';
import Logo from '../components/ui/Logo';
import ThemeToggle from '../components/ui/ThemeToggle';
import toast from 'react-hot-toast';

export default function LoginPage() {
  const [mode, setMode] = useState('login'); // 'login' | 'register' | 'forgot'
  const [selectedRole, setSelectedRole] = useState(ROLES.INSPECTOR);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [showPass, setShowPass] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const {
    login,
    loginDemo,
    register,
    demoAuthEnabled,
    backendReachable,
    authNotice,
    clearAuthNotice,
    refreshSession,
  } = useAuth();
  const navigate = useNavigate();

  const handleRoleChange = (role) => {
    setSelectedRole(role);
    setError('');
    setEmail('');
    setPassword('');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);

    try {
      if (mode === 'login') {
        await login(email, password, true, selectedRole);
        toast.success(`Welcome back to NetQ Check (${selectedRole})!`);
        navigate('/dashboard');
      } else if (mode === 'register') {
        await register(email, password, name);
        toast.success('Inspector account created successfully!');
        navigate('/dashboard');
      } else {
        setError('Self-service email password reset is disabled in this environment (no SMTP email service configured). Please contact your System Administrator.');
      }
    } catch (err) {
      setError(err.message || 'An error occurred. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  const handleQuickLogin = async (role = selectedRole) => {
    setError('');
    setLoading(true);
    try {
      const signedUser = await loginDemo(role, true);
      toast.success(`Signed in as ${signedUser.role}!`);
      navigate('/dashboard');
    } catch (err) {
      setError(err.message || 'Demo authentication failed.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[var(--bg-main)] text-[var(--text-primary)] flex flex-col items-center justify-center px-4 py-10 relative transition-colors">
      {/* Top-right Theme Toggle */}
      <div className="absolute top-4 right-4 sm:top-6 sm:right-6">
        <ThemeToggle />
      </div>

      {/* Top Centered Brand */}
      <div className="mb-6 flex flex-col items-center">
        <Logo size="xl" showTagline={false} />
        <p className="text-xs text-[var(--text-secondary)] mt-2 tracking-wide">
          Packaged Commodity Compliance &amp; Inspection Platform
        </p>
      </div>

      {/* Centered Login Card */}
      <div className="w-full max-w-md bg-[var(--bg-card)] border border-[var(--color-border)] rounded-lg shadow-card p-6 sm:p-8 transition-colors">
        <div className="mb-6 text-center">
          <h1 className="text-2xl font-bold text-[var(--text-primary)]">
            {mode === 'login' ? 'Welcome Back' : mode === 'register' ? 'Create Account' : 'Reset Password'}
          </h1>
          <p className="text-sm text-[var(--text-secondary)] mt-1">
            {mode === 'login'
              ? 'Sign in to continue to NetQ Check'
              : mode === 'register'
                ? 'Fill in the details below to get started'
                : 'Self-service email reset is unavailable (no SMTP email server configured). Contact your System Administrator.'}
          </p>
        </div>

        {mode === 'login' && (
          <div className="mb-5 grid grid-cols-2 gap-2" aria-label="Choose login portal">
            {[ROLES.INSPECTOR, ROLES.ADMIN].map(role => (
              <button key={role} type="button" id={`role-chip-${role.toLowerCase()}`}
                aria-pressed={selectedRole === role}
                onClick={() => handleRoleChange(role)}
                className={`rounded-lg border px-3 py-2.5 text-sm font-semibold transition-colors ${selectedRole === role ? 'bg-[#0F766E] border-[#0F766E] text-white' : 'bg-[var(--bg-card)] text-[var(--text-secondary)] border-[var(--color-border)] hover:border-[#0F766E]/50'}`}>
                {role === ROLES.INSPECTOR ? 'Inspector' : 'Admin'}
              </button>
            ))}
          </div>
        )}

        {(error || authNotice) && (
          <div className="flex items-start gap-2 p-3 bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-800/60 rounded-lg text-sm text-red-700 dark:text-red-300 mb-4">
            <AlertCircle className="w-4 h-4 text-red-600 dark:text-red-400 flex-shrink-0 mt-0.5" />
            <span>{error || authNotice}</span>
          </div>
        )}

        {!backendReachable && (
          <div className="flex items-center justify-between gap-2 p-3 bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/60 rounded-lg text-xs text-amber-800 dark:text-amber-200 mb-4">
            <span>Backend server did not respond yet (it may be waking up).</span>
            <button
              type="button"
              onClick={() => { clearAuthNotice?.(); refreshSession?.(); }}
              className="font-semibold underline whitespace-nowrap"
            >
              Retry
            </button>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === 'register' && (
            <div>
              <label htmlFor="login-name" className="form-label">Full Name</label>
              <div className="relative">
                <User className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-[var(--text-secondary)]" />
                <input
                  id="login-name"
                  type="text"
                  className="form-input pl-9"
                  placeholder="Your full name"
                  value={name}
                  onChange={e => setName(e.target.value)}
                  required
                />
              </div>
            </div>
          )}

          <div>
            <label htmlFor="login-email" className="form-label">Email Address</label>
            <div className="relative">
              <Mail className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-[var(--text-secondary)]" />
              <input
                id="login-email"
                type="email"
                className="form-input pl-9"
                placeholder="you@example.com"
                value={email}
                onChange={e => setEmail(e.target.value)}
                required
                autoComplete="email"
              />
            </div>
          </div>

          {mode !== 'forgot' && (
            <div>
              <label htmlFor="login-password" className="form-label">Password</label>
              <div className="relative">
                <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-[var(--text-secondary)]" />
                <input
                  id="login-password"
                  type={showPass ? 'text' : 'password'}
                  className="form-input pl-9 pr-10"
                  placeholder="Min. 6 characters"
                  value={password}
                  onChange={e => setPassword(e.target.value)}
                  required
                  autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                />
                <button
                  type="button"
                  onClick={() => setShowPass(!showPass)}
                  aria-label={showPass ? 'Hide password' : 'Show password'}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors"
                  tabIndex={-1}
                >
                  {showPass ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>
          )}

          {mode === 'login' && (
            <div className="flex justify-end">
              <button
                type="button"
                id="forgot-password-btn"
                onClick={() => { setMode('forgot'); setError(''); }}
                className="text-xs text-[var(--text-secondary)] hover:text-[#0F766E] dark:hover:text-[#2DD4BF] hover:underline"
              >
                Forgot password?
              </button>
            </div>
          )}

          <Button
            type="submit"
            variant="primary"
            size="lg"
            loading={loading}
            className="w-full"
            id="login-submit-btn"
          >
            {mode === 'login' ? `Sign In as ${selectedRole}` : mode === 'register' ? 'Create Inspector Account' : 'Reset Instructions'}
            <ArrowRight className="w-4 h-4" />
          </Button>
        </form>

        {mode === 'login' && demoAuthEnabled && (
          <button
            type="button"
            id="use-demo-btn"
            onClick={() => handleQuickLogin(selectedRole)}
            disabled={loading}
            className="w-full mt-3 py-2.5 px-3 text-xs font-medium text-[var(--text-primary)] bg-[var(--bg-elevated)] border border-[var(--color-border)] rounded-lg hover:border-[#0F766E]/50 transition-colors flex items-center justify-center gap-1.5"
          >
            <Sparkles className="w-3.5 h-3.5 text-[#0F766E] dark:text-[#2DD4BF]" />
            Demo Sign In ({selectedRole})
          </button>
        )}

        <div className="mt-5 text-center text-sm text-[var(--text-secondary)]">
          {mode === 'login' ? (
            <>
              Don&apos;t have an account?{' '}
              <button
                id="switch-to-register"
                onClick={() => { setMode('register'); setError(''); }}
                className="text-[#0F766E] dark:text-[#2DD4BF] font-medium hover:underline"
              >
                Create Account
              </button>
            </>
          ) : mode === 'register' ? (
            <>
              Already have an account?{' '}
              <button
                id="switch-to-login"
                onClick={() => { setMode('login'); setError(''); }}
                className="text-[#0F766E] dark:text-[#2DD4BF] font-medium hover:underline"
              >
                Sign In
              </button>
            </>
          ) : (
            <button
              type="button"
              id="back-to-login-btn"
              onClick={() => { setMode('login'); setError(''); }}
              className="text-[#0F766E] dark:text-[#2DD4BF] font-medium hover:underline"
            >
              Back to Sign In
            </button>
          )}
        </div>

        <div className="mt-6 p-3 bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/50 rounded-lg">
          <p className="text-[11px] text-amber-800 dark:text-amber-300 text-center leading-relaxed">
            Demonstration environment. Compliance results require verification by qualified officers.
          </p>
        </div>
      </div>

      {/* Footer */}
      <footer className="mt-6 text-center">
        <p className="text-xs font-semibold tracking-widest uppercase text-[var(--text-secondary)]">
          Scan. Verify. Comply.
        </p>
      </footer>
    </div>
  );
}
