import { NavLink, useNavigate } from 'react-router-dom';
import {
  LayoutDashboard, Camera, History, FileText, ShieldCheck,
  Package, Settings, LogOut, X, ScrollText
} from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import Logo from '../ui/Logo';

export default function Sidebar({ mobileOpen = false, onClose = () => {} }) {
  const { user, logout, checkRole, ROLES } = useAuth();
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    onClose();
    navigate('/');
  };

  const navItems = [
    { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
    { to: '/scan', label: 'Scan Product', icon: Camera },
    { to: '/history', label: 'Inspection History', icon: History },
    { to: '/products', label: 'Products', icon: Package },
    { to: '/reports', label: 'Reports', icon: FileText },
    { to: '/rules', label: 'Compliance Rules', icon: ShieldCheck },
    ...(checkRole([ROLES.ADMIN, ROLES.SUPERVISOR])
      ? [{ to: '/audit', label: 'Audit Logs', icon: ScrollText }]
      : []),
    { to: '/settings', label: 'Settings', icon: Settings },
  ];

  return (
    <>
      {/* Mobile Backdrop */}
      {mobileOpen && (
        <div
          className="fixed inset-0 bg-[#142B3B]/60 backdrop-blur-xs z-40 lg:hidden"
          onClick={onClose}
        />
      )}

      <aside
        className={`fixed left-0 top-0 h-screen w-64 bg-[var(--bg-card)] border-r border-[var(--color-border)] flex flex-col z-50 transition-transform duration-200 ease-in-out ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'
        }`}
      >
        {/* Logo */}
        <div className="flex items-center justify-between px-5 h-16 border-b border-[var(--color-border)] flex-shrink-0">
          <Logo size="md" showTagline={true} />
          {/* Close button for mobile */}
          <button
            onClick={onClose}
            className="lg:hidden text-[var(--text-secondary)] hover:text-[var(--text-primary)] p-1"
            aria-label="Close menu"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Navigation */}
        <nav className="flex-1 px-3 py-4 space-y-1 overflow-y-auto">
          {navItems.map(item => (
            <NavLink
              key={item.to}
              to={item.to}
              onClick={onClose}
              id={`sidebar-${item.label.toLowerCase().replace(/\s+/g, '-')}`}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors duration-150 ${
                  isActive
                    ? 'bg-[#0F766E]/10 dark:bg-[#0F766E]/25 text-[#0F766E] dark:text-[#2DD4BF] border border-[#0F766E]/25 font-semibold'
                    : 'text-[var(--text-secondary)] border border-transparent hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)]'
                }`
              }
            >
              <item.icon className="w-4 h-4 flex-shrink-0" />
              {item.label}
            </NavLink>
          ))}
        </nav>

        {/* User Profile Footer */}
        <div className="px-3 pb-4 flex-shrink-0 border-t border-[var(--color-border)] pt-3">
          <div className="flex items-center gap-2.5 px-3 py-2 rounded-lg hover:bg-[var(--bg-elevated)] transition-colors">
            <div className="w-8 h-8 rounded-full bg-[#0F766E]/15 border border-[#0F766E]/35 flex items-center justify-center flex-shrink-0">
              <span className="text-[#0F766E] dark:text-[#2DD4BF] font-bold text-xs">
                {user?.displayName?.charAt(0) || 'U'}
              </span>
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-[var(--text-primary)] text-xs font-semibold truncate">{user?.displayName || 'User'}</div>
              <div className="text-[var(--text-secondary)] text-[10px] truncate">{user?.email || ''}</div>
            </div>
          </div>
          <button
            onClick={handleLogout}
            id="sidebar-logout-btn"
            className="flex items-center gap-2 w-full px-3 py-2 rounded-lg text-sm text-[var(--text-secondary)] hover:text-red-600 dark:hover:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/30 transition-all mt-1"
          >
            <LogOut className="w-4 h-4" />
            Sign Out
          </button>
        </div>
      </aside>
    </>
  );
}
