import { useState } from 'react';
import { Link, NavLink } from 'react-router-dom';
import { Menu, X, ChevronRight } from 'lucide-react';
import Logo from '../ui/Logo';
import ThemeToggle from '../ui/ThemeToggle';

const NAV_LINKS = [
  { to: '/', label: 'Home' },
  { to: '/how-it-works', label: 'How It Works' },
  { to: '/compliance-rules', label: 'Compliance Rules' },
  { to: '/about', label: 'About' },
];

export default function Navbar() {
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <header className="bg-[var(--bg-card)]/95 backdrop-blur-sm border-b border-[var(--color-border)] shadow-nav sticky top-0 z-50 transition-colors">
      <div className="page-container">
        <div className="flex items-center justify-between h-16">
          {/* Logo */}
          <Link to="/" className="flex items-center group">
            <Logo size="md" showTagline={true} />
          </Link>

          {/* Desktop Nav */}
          <nav className="hidden md:flex items-center gap-1">
            {NAV_LINKS.map(link => (
              <NavLink
                key={link.to}
                to={link.to}
                end={link.to === '/'}
                className={({ isActive }) =>
                  `px-3.5 py-2 rounded-lg text-sm font-medium transition-colors ${
                    isActive
                      ? 'text-[#0F766E] dark:text-[#2DD4BF] bg-[#0F766E]/10 dark:bg-[#0F766E]/25 border border-[#0F766E]/25 font-semibold'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)]'
                  }`
                }
              >
                {link.label}
              </NavLink>
            ))}
          </nav>

          {/* Right side */}
          <div className="flex items-center gap-2.5">
            <ThemeToggle />
            <Link
              to="/login"
              id="nav-login-btn"
              className="hidden md:flex btn btn-primary text-sm shadow-sm"
            >
              Login
              <ChevronRight className="w-4 h-4" />
            </Link>
            <button
              className="md:hidden p-2 rounded-lg text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] transition-colors"
              onClick={() => setMobileOpen(!mobileOpen)}
              aria-label="Toggle menu"
              id="mobile-menu-toggle"
            >
              {mobileOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
            </button>
          </div>
        </div>
      </div>

      {/* Mobile Menu */}
      {mobileOpen && (
        <div className="md:hidden border-t border-[var(--color-border)] bg-[var(--bg-card)] animate-fade-in">
          <div className="page-container py-3 space-y-1">
            {NAV_LINKS.map(link => (
              <NavLink
                key={link.to}
                to={link.to}
                end={link.to === '/'}
                onClick={() => setMobileOpen(false)}
                className={({ isActive }) =>
                  `block px-4 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                    isActive
                      ? 'text-[#0F766E] dark:text-[#2DD4BF] bg-[#0F766E]/10 dark:bg-[#0F766E]/25 border border-[#0F766E]/25 font-semibold'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)]'
                  }`
                }
              >
                {link.label}
              </NavLink>
            ))}
            <div className="pt-2 pb-1">
              <Link
                to="/login"
                onClick={() => setMobileOpen(false)}
                className="btn btn-primary w-full text-sm justify-center shadow-sm"
                id="mobile-login-btn"
              >
                Login
              </Link>
            </div>
          </div>
        </div>
      )}
    </header>
  );
}

