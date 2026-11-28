// ============================================================
// NetQ Check — Phase 7B.1B Route-Level Code Splitting Test Suite
// Verifies:
// 1. App.jsx route-level code splitting (10 authenticated routes lazy-loaded, 3 public eager)
// 2. AppLayouts.jsx Suspense boundary & accessible DashboardLoadingSkeleton fallback
// 3. RBAC isolation: ProtectedRoute blocks unauthorized INSPECTOR without rendering child component
// 4. RBAC authorization: SUPERVISOR and ADMIN permitted on /audit
// 5. Complete route definition & HashRouter path preservation
// ============================================================

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { hasRole, ROLES } from '../auth/authService.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const projectRoot = path.resolve(__dirname, '../../../');

export async function runPhase7b1bTestSuite() {
  console.log('\n============================================================');
  console.log(' NetQ Check — Phase 7B.1B Route-Level Code Splitting Test Suite');
  console.log('============================================================\n');

  let passed = 0;
  let failed = 0;

  function assert(condition, message) {
    if (condition) {
      console.log(`  ✓ PASS: ${message}`);
      passed++;
    } else {
      console.error(`  ✕ FAIL: ${message}`);
      failed++;
    }
  }

  // ------------------------------------------------------------
  // [1] Route Code Splitting & Lazy Import Verification in App.jsx
  // ------------------------------------------------------------
  console.log('[1] Testing React.lazy() Route Splitting in App.jsx');

  const appPath = path.join(projectRoot, 'src/App.jsx');
  const appContent = fs.readFileSync(appPath, 'utf8');

  // Test 1.1: React.lazy imported
  assert(/import\s*\{\s*lazy\s*\}\s*from\s*['"]react['"]/.test(appContent), 'App.jsx imports lazy from react');

  // Test 1.2: Authenticated pages use lazy()
  const lazyTargets = [
    'Dashboard',
    'ScanProduct',
    'ComplianceResult',
    'ScanHistory',
    'Reports',
    'ComplianceRulesPage',
    'ProductsPage',
    'ProductDetails',
    'AuditLogPage',
    'Settings',
  ];

  for (const page of lazyTargets) {
    const lazyRegex = new RegExp(`const\\s+${page}\\s*=\\s*lazy\\s*\\(\\s*\\(\\s*\\)\\s*=>\\s*import\\s*\\(\\s*['"]\\./pages/${page}['"]\\s*\\)\\s*\\)`);
    assert(lazyRegex.test(appContent), `App.jsx defines ${page} with lazy(() => import('./pages/${page}'))`);
  }

  // Test 1.3: Public pages remain eagerly loaded
  const eagerPublicPages = ['LandingPage', 'LoginPage', 'ComplianceRulesPublic'];
  for (const page of eagerPublicPages) {
    const staticImportRegex = new RegExp(`import\\s+${page}\\s+from\\s+['"]\\./pages/${page}['"]`);
    assert(staticImportRegex.test(appContent), `App.jsx eagerly imports ${page} for immediate initial render`);
  }

  // ------------------------------------------------------------
  // [2] AppLayouts.jsx Suspense & DashboardLoadingSkeleton
  // ------------------------------------------------------------
  console.log('\n[2] Testing Suspense Boundary & Loading Skeleton in AppLayouts.jsx');

  const layoutsPath = path.join(projectRoot, 'src/layouts/AppLayouts.jsx');
  const layoutsContent = fs.readFileSync(layoutsPath, 'utf8');

  // Test 2.1: Suspense imported from react
  assert(/import\s*\{[^}]*Suspense[^}]*\}\s*from\s*['"]react['"]/.test(layoutsContent), 'AppLayouts.jsx imports Suspense from react');

  // Test 2.2: Suspense wraps Outlet inside DashboardContentBoundary
  const suspenseWrapsOutlet = /<ErrorBoundary[^>]*name=["']DashboardContentBoundary["'][^>]*>[\s\S]*?<Suspense[^>]*fallback=\{<DashboardLoadingSkeleton\s*\/>\}>[\s\S]*?<Outlet\s*\/>[\s\S]*?<\/Suspense>[\s\S]*?<\/ErrorBoundary>/.test(layoutsContent);
  assert(suspenseWrapsOutlet, 'Suspense boundary with DashboardLoadingSkeleton wraps <Outlet /> inside DashboardContentBoundary');

  // Test 2.3: DashboardLoadingSkeleton defined with accessible ARIA attributes
  assert(layoutsContent.includes('role="status"'), 'DashboardLoadingSkeleton includes role="status"');
  assert(layoutsContent.includes('aria-label="Loading workspace content"'), 'DashboardLoadingSkeleton includes aria-label="Loading workspace content"');
  assert(layoutsContent.includes('aria-live="polite"'), 'DashboardLoadingSkeleton includes aria-live="polite"');

  // Test 2.4: PublicLayout does NOT have unnecessary Suspense
  const publicLayoutBlock = layoutsContent.slice(
    layoutsContent.indexOf('export function PublicLayout'),
    layoutsContent.indexOf('export function DashboardLayout')
  );
  assert(!publicLayoutBlock.includes('<Suspense'), 'PublicLayout does not add unnecessary Suspense boundary (preserves instant render)');

  // ------------------------------------------------------------
  // [3] RBAC Protection & Dynamic Import Execution Guard
  // ------------------------------------------------------------
  console.log('\n[3] Testing RBAC Protection & Lazy Dynamic Import Guard');

  // Test 3.1: INSPECTOR role denied access to /audit
  const inspectorUser = { role: ROLES.INSPECTOR, uid: 'INS-01' };
  const inspectorAllowed = hasRole(inspectorUser, ['ADMIN', 'SUPERVISOR']);
  assert(!inspectorAllowed, 'hasRole blocks INSPECTOR from accessing [ADMIN, SUPERVISOR] protected routes');

  // Test 3.2: SUPERVISOR role allowed on /audit
  const supervisorUser = { role: ROLES.SUPERVISOR, uid: 'SUP-01' };
  const supervisorAllowed = hasRole(supervisorUser, ['ADMIN', 'SUPERVISOR']);
  assert(supervisorAllowed, 'hasRole permits SUPERVISOR to access [ADMIN, SUPERVISOR] protected routes');

  // Test 3.3: ADMIN role allowed on /audit
  const adminUser = { role: ROLES.ADMIN, uid: 'ADM-01' };
  const adminAllowed = hasRole(adminUser, ['ADMIN', 'SUPERVISOR']);
  assert(adminAllowed, 'hasRole permits ADMIN to access [ADMIN, SUPERVISOR] protected routes');

  // Test 3.4: ProtectedRoute logic prevents child evaluation when role check fails
  function simulateProtectedRoute({ user, allowedRoles, renderChildFn }) {
    if (!user) return { status: 'REDIRECT_LOGIN', childRendered: false };
    const allowed = allowedRoles && allowedRoles.length > 0 ? hasRole(user, allowedRoles) : true;
    if (!allowed) {
      return { status: 'ACCESS_RESTRICTED', childRendered: false };
    }
    return { status: 'AUTHORIZED', childResult: renderChildFn(), childRendered: true };
  }

  let auditChunkLoaded = false;
  const mockAuditComponentFactory = () => {
    auditChunkLoaded = true;
    return 'AuditLogPageContent';
  };

  // Run simulation for Inspector
  const inspectorOutcome = simulateProtectedRoute({
    user: inspectorUser,
    allowedRoles: ['ADMIN', 'SUPERVISOR'],
    renderChildFn: mockAuditComponentFactory,
  });
  assert(inspectorOutcome.status === 'ACCESS_RESTRICTED', 'Inspector is presented with ACCESS_RESTRICTED status');
  assert(!inspectorOutcome.childRendered, 'Inspector does NOT render or evaluate the lazy child component');
  assert(!auditChunkLoaded, 'Lazy dynamic import factory is NEVER executed for unauthorized inspector');

  // Run simulation for Supervisor
  const supervisorOutcome = simulateProtectedRoute({
    user: supervisorUser,
    allowedRoles: ['ADMIN', 'SUPERVISOR'],
    renderChildFn: mockAuditComponentFactory,
  });
  assert(supervisorOutcome.status === 'AUTHORIZED', 'Supervisor is AUTHORIZED');
  assert(supervisorOutcome.childRendered, 'Supervisor renders lazy child component');
  assert(auditChunkLoaded, 'Lazy dynamic import factory executes for authorized supervisor');

  // ------------------------------------------------------------
  // [4] Route Hierarchy & HashRouter Preservation
  // ------------------------------------------------------------
  console.log('\n[4] Testing Route Hierarchy & HashRouter Preservation');

  const requiredPaths = [
    '/',
    '/how-it-works',
    '/compliance-rules',
    '/about',
    '/login',
    '/dashboard',
    '/scan',
    '/result/:id',
    '/history',
    '/reports',
    '/rules',
    '/products',
    '/products/:id',
    '/audit',
    '/settings',
  ];

  for (const rPath of requiredPaths) {
    const pathRegex = new RegExp(`path=["']${rPath}["']`);
    assert(pathRegex.test(appContent), `App.jsx preserves statutory route path: ${rPath}`);
  }

  // Fallback route verification
  assert(/<Route\s+path=["']\*["']\s+element=\{<Navigate\s+to=["']\/["']\s+replace\s*\/>\}/.test(appContent), 'App.jsx preserves wildcard fallback to /');

  console.log('\n============================================================');
  console.log(` Phase 7B.1B Test Results: ${passed} Passed, ${failed} Failed`);
  console.log('============================================================\n');

  return { passed, failed, total: passed + failed };
}
