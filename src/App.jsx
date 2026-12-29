import { lazy } from 'react';
import { HashRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import { Toaster } from 'react-hot-toast';
import { AuthProvider } from './contexts/AuthContext';
import { ThemeProvider } from './contexts/ThemeContext';
import { PublicLayout, DashboardLayout } from './layouts/AppLayouts';
import ProtectedRoute from './components/auth/ProtectedRoute';
import ErrorBoundary from './components/error/ErrorBoundary';

// Public Pages (Eagerly loaded for instantaneous FCP/LCP)
import LandingPage from './pages/LandingPage';
import LoginPage from './pages/LoginPage';
import ComplianceRulesPublic from './pages/ComplianceRulesPublic';

// Authenticated Pages (Lazy loaded for route-level code splitting)
const Dashboard = lazy(() => import('./pages/Dashboard'));
const ScanProduct = lazy(() => import('./pages/ScanProduct'));
const ComplianceResult = lazy(() => import('./pages/ComplianceResult'));
const ScanHistory = lazy(() => import('./pages/ScanHistory'));
const Reports = lazy(() => import('./pages/Reports'));
const ComplianceRulesPage = lazy(() => import('./pages/ComplianceRulesPage'));
const ProductsPage = lazy(() => import('./pages/ProductsPage'));
const ProductDetails = lazy(() => import('./pages/ProductDetails'));
const AuditLogPage = lazy(() => import('./pages/AuditLogPage'));
const Settings = lazy(() => import('./pages/Settings'));

export default function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <Router>
        <ErrorBoundary name="RootApplicationBoundary" title="NetQ Check Encountered an Unexpected Error">
          <Routes>
            {/* Public Routes */}
            <Route element={<PublicLayout />}>
              <Route path="/" element={<LandingPage />} />
              <Route path="/how-it-works" element={<LandingPage />} />
              <Route path="/compliance-rules" element={<ComplianceRulesPublic />} />
              <Route path="/about" element={<LandingPage />} />
            </Route>

            {/* Auth Routes */}
            <Route path="/login" element={<LoginPage />} />

            {/* Protected Dashboard Routes */}
            <Route element={<DashboardLayout />}>
              <Route path="/dashboard" element={<Dashboard />} />
              <Route path="/scan" element={<ScanProduct />} />
              <Route path="/result/:id" element={<ComplianceResult />} />
              <Route path="/history" element={<ScanHistory />} />
              <Route path="/reports" element={<Reports />} />
              <Route path="/rules" element={<ComplianceRulesPage />} />
              <Route path="/products" element={<ProductsPage />} />
              <Route path="/products/:id" element={<ProductDetails />} />
              <Route
                path="/audit"
                element={
                  <ProtectedRoute allowedRoles={['ADMIN', 'SUPERVISOR']}>
                    <AuditLogPage />
                  </ProtectedRoute>
                }
              />
              <Route path="/settings" element={<Settings />} />
            </Route>

            {/* Fallback */}
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </ErrorBoundary>

        <Toaster
          position="top-right"
          containerStyle={{ top: 72 }}
          toastOptions={{
            duration: 3500,
            style: {
              background: 'var(--bg-card)',
              color: 'var(--text-primary)',
              border: '1px solid var(--color-border)',
              borderRadius: '8px',
              fontSize: '13px',
              fontFamily: 'Inter, sans-serif',
            },
            success: {
              iconTheme: { primary: '#0F766E', secondary: '#FFFFFF' },
            },
            error: {
              iconTheme: { primary: '#DC2626', secondary: '#FFFFFF' },
            },
          }}
        />
      </Router>
    </AuthProvider>
  </ThemeProvider>
  );
}
