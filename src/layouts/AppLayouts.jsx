import { useState, Suspense } from 'react';
import { Outlet, Navigate, Link, useNavigate } from 'react-router-dom';
import Navbar from '../components/navigation/Navbar';
import Sidebar from '../components/navigation/Sidebar';
import { useAuth } from '../contexts/AuthContext';
import { Menu, LogOut, Settings, ChevronDown } from 'lucide-react';
import Logo from '../components/ui/Logo';
import ThemeToggle from '../components/ui/ThemeToggle';
import toast from 'react-hot-toast';
import ErrorBoundary from '../components/error/ErrorBoundary';
import EphemeralStorageNotice from '../components/ui/EphemeralStorageNotice';

export function PublicLayout() {
  return (
    <div className="min-h-screen bg-[var(--bg-main)] text-[var(--text-primary)] transition-colors">
      <Navbar />
      <main>
        <Outlet />
      </main>
      <footer className="bg-[var(--bg-card)] border-t border-[var(--color-border)] text-[var(--text-primary)] py-10 mt-16 transition-colors">
        <div className="page-container">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
            <div>
              <div className="mb-3">
                <Logo size="md" showTagline={true} />
              </div>
              <p className="text-[var(--text-secondary)] text-xs leading-relaxed">
                Smart Compliance & Inspection System for Packaged Commodities. Automated preliminary screening under Legal Metrology (Packaged Commodities) Rules, 2011.
              </p>
            </div>
            <div>
              <h4 className="font-semibold text-sm text-[var(--text-primary)] mb-3">Quick Links</h4>
              <ul className="space-y-1.5 text-xs text-[var(--text-secondary)]">
                <li><Link to="/" className="hover:text-[#0F766E] dark:hover:text-[#2DD4BF] transition-colors">Home</Link></li>
                <li><Link to="/how-it-works" className="hover:text-[#0F766E] dark:hover:text-[#2DD4BF] transition-colors">How It Works</Link></li>
                <li><Link to="/compliance-rules" className="hover:text-[#0F766E] dark:hover:text-[#2DD4BF] transition-colors">Compliance Rules</Link></li>
                <li><Link to="/login" className="hover:text-[#0F766E] dark:hover:text-[#2DD4BF] transition-colors">Login</Link></li>
              </ul>
            </div>
            <div>
              <h4 className="font-semibold text-sm text-[var(--text-primary)] mb-3">Legal Notice</h4>
              <p className="text-[var(--text-secondary)] text-xs leading-relaxed">
                This tool provides automated preliminary screening only. It does not constitute legal advice. Final determination requires verification against applicable rules and inspection by a qualified officer.
              </p>
            </div>
          </div>
          <div className="border-t border-[var(--color-border)] mt-8 pt-6 text-center text-xs text-[var(--text-secondary)]">
            © 2026 NetQ Check. Built for compliance professionals. All rights reserved.
          </div>
        </div>
      </footer>
    </div>
  );
}

export function DashboardLayout() {
  const { user, loading, ephemeralStorage } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background">
        <div className="text-center">
          <div className="w-10 h-10 border-4 border-primary border-t-transparent rounded-full animate-spin mx-auto mb-3" />
          <p className="text-gray-500 text-sm">Loading NetQ Check…</p>
        </div>
      </div>
    );
  }

  if (!user) return <Navigate to="/login" replace />;

  return (
    <div className="min-h-screen bg-background flex">
      {/* Sidebar (handles desktop + mobile drawer) */}
      <Sidebar mobileOpen={mobileOpen} onClose={() => setMobileOpen(false)} />

      {/* Main Content */}
      <div className="flex-1 lg:ml-64 min-w-0">
        <DashboardTopbar onOpenMobile={() => setMobileOpen(true)} />
        <main className="p-4 sm:p-6 page-enter">
          {ephemeralStorage && <EphemeralStorageNotice />}
          <ErrorBoundary name="DashboardContentBoundary" title="Inspection Workspace Encountered an Issue">
            <Suspense fallback={<DashboardLoadingSkeleton />}>
              <Outlet />
            </Suspense>
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}

function DashboardTopbar({ onOpenMobile }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [dropdownOpen, setDropdownOpen] = useState(false);

  const handleLogout = () => {
    logout();
    toast.success('Signed out successfully');
    navigate('/login');
  };

  return (
    <header className="h-16 bg-[var(--bg-card)] border-b border-[var(--color-border)] px-3 sm:px-6 flex items-center justify-between gap-2 sticky top-0 z-40 transition-colors">
      <div className="flex items-center gap-2 sm:gap-3 min-w-0">
        {/* Mobile: Hamburger toggle */}
        <button
          onClick={onOpenMobile}
          className="lg:hidden text-[var(--text-primary)] hover:text-[#0F766E] p-1.5 rounded-lg border border-[var(--color-border)] bg-[var(--bg-elevated)] flex-shrink-0"
          aria-label="Open sidebar menu"
          id="mobile-hamburger-btn"
        >
          <Menu className="w-5 h-5" />
        </button>

        {/* Mobile logo */}
        <div className="lg:hidden flex items-center min-w-0 overflow-hidden">
          <Logo size="sm" showTagline={false} />
        </div>
      </div>

      {/* Theme Toggle, User profile & Logout bar */}
      <div className="flex items-center gap-1.5 sm:gap-3 flex-shrink-0">
        <ThemeToggle />

        {/* Vertical divider */}
        <div className="h-6 w-px bg-[var(--color-border)] hidden sm:block" />

        {/* User profile with dropdown toggle */}
        <div className="relative">
          <button
            onClick={() => setDropdownOpen(!dropdownOpen)}
            className="flex items-center gap-2 p-1 sm:p-1.5 rounded-lg hover:bg-[var(--bg-elevated)] transition-colors focus:outline-none"
            id="topbar-user-menu-btn"
            title="User Profile Menu"
          >
            <div className="text-right hidden sm:block">
              <div className="text-xs font-semibold text-[var(--text-primary)]">{user?.displayName || 'User'}</div>
              <div className="text-[10px] font-semibold text-[var(--text-secondary)] uppercase tracking-wider">{user?.role || 'Inspector'}</div>
            </div>
            <div className="w-9 h-9 rounded-full bg-[#0F766E]/15 border border-[#0F766E]/35 flex items-center justify-center text-[#0F766E] dark:text-[#2DD4BF] font-bold text-sm">
              {user?.displayName?.charAt(0) || 'U'}
            </div>
            <ChevronDown className="w-3.5 h-3.5 text-[var(--text-secondary)] hidden sm:block" />
          </button>

          {/* User Dropdown Menu */}
          {dropdownOpen && (
            <>
              <div
                className="fixed inset-0 z-40"
                onClick={() => setDropdownOpen(false)}
              />
              <div className="absolute right-0 mt-2 w-56 bg-[var(--bg-card)] rounded-lg shadow-card-hover border border-[var(--color-border)] py-1.5 z-50 animate-fade-in">
                <div className="px-3.5 py-2.5 border-b border-[var(--color-border)]">
                  <div className="text-xs font-bold text-[var(--text-primary)] truncate">{user?.displayName}</div>
                  <div className="text-[11px] text-[var(--text-secondary)] font-mono truncate">{user?.email}</div>
                  <span className="inline-block mt-1 px-2 py-0.5 text-[10px] font-semibold text-[#0F766E] dark:text-[#2DD4BF] bg-[#0F766E]/10 dark:bg-[#0F766E]/25 border border-[#0F766E]/30 rounded">
                    {user?.role}
                  </span>
                </div>
                <div className="py-1">
                  <Link
                    to="/settings"
                    onClick={() => setDropdownOpen(false)}
                    className="flex items-center gap-2 px-3.5 py-2 text-xs text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] transition-colors"
                  >
                    <Settings className="w-3.5 h-3.5 text-[var(--text-secondary)]" />
                    <span>Account Settings</span>
                  </Link>
                </div>
                <div className="border-t border-[var(--color-border)] pt-1">
                  <button
                    onClick={() => {
                      setDropdownOpen(false);
                      handleLogout();
                    }}
                    id="topbar-dropdown-logout-btn"
                    className="flex items-center gap-2 w-full px-3.5 py-2 text-xs font-medium text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/30 transition-colors"
                  >
                    <LogOut className="w-3.5 h-3.5" />
                    <span>Sign Out</span>
                  </button>
                </div>
              </div>
            </>
          )}
        </div>

        {/* Vertical divider */}
        <div className="h-6 w-px bg-[var(--color-border)]" />

        {/* Logout Bar Button */}
        <button
          onClick={handleLogout}
          id="topbar-logout-btn"
          aria-label="Sign Out"
          className="flex items-center gap-1.5 px-2 sm:px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] hover:text-red-600 dark:hover:text-red-400 bg-[var(--bg-elevated)] hover:bg-red-50 dark:hover:bg-red-950/30 border border-[var(--color-border)] hover:border-red-300 dark:hover:border-red-800 rounded-lg transition-colors"
          title="Sign Out of NetQ Check"
        >
          <LogOut className="w-3.5 h-3.5 text-[var(--text-secondary)]" />
          <span className="font-medium hidden sm:inline">Logout</span>
        </button>
      </div>
    </header>
  );
}

export function DashboardLoadingSkeleton() {
  return (
    <div
      className="space-y-6 animate-pulse"
      role="status"
      aria-label="Loading workspace content"
      aria-live="polite"
    >
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-2 border-b border-[var(--color-border)]">
        <div className="space-y-2">
          <div className="h-7 w-48 bg-[var(--bg-elevated)] rounded-lg" />
          <div className="h-4 w-72 bg-[var(--bg-card)] rounded" />
        </div>
        <div className="h-9 w-32 bg-[var(--bg-elevated)] rounded-lg" />
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {[1, 2, 3, 4].map((i) => (
          <div
            key={i}
            className="p-5 bg-[var(--bg-card)] rounded-lg border border-[var(--color-border)] space-y-3"
          >
            <div className="flex items-center justify-between">
              <div className="h-4 w-20 bg-[var(--bg-elevated)] rounded" />
              <div className="w-8 h-8 rounded-lg bg-[#0F766E]/15" />
            </div>
            <div className="h-8 w-16 bg-[var(--bg-elevated)] rounded" />
            <div className="h-3 w-28 bg-[var(--bg-elevated)]/60 rounded" />
          </div>
        ))}
      </div>

      <div className="p-6 bg-[var(--bg-card)] rounded-lg border border-[var(--color-border)] space-y-4">
        <div className="flex items-center justify-between pb-3 border-b border-[var(--color-border)]">
          <div className="h-5 w-36 bg-[var(--bg-elevated)] rounded" />
          <div className="h-4 w-24 bg-[var(--bg-elevated)]/60 rounded" />
        </div>
        <div className="space-y-3 pt-2">
          <div className="h-10 bg-[var(--bg-elevated)]/60 rounded-lg" />
          <div className="h-10 bg-[var(--bg-elevated)]/60 rounded-lg" />
          <div className="h-10 bg-[var(--bg-elevated)]/60 rounded-lg" />
        </div>
      </div>
    </div>
  );
}



