/**
 * Phase 10G Frontend Unit Tests: Python Compliance & SQLite Persistence Service
 * Run with: node src/services/__tests__/phase10gCompliancePersistence.test.js
 */

import assert from 'node:assert/strict';
import {
  PythonBackendError,
  classifyBackendError,
  evaluateComplianceWithPython,
  persistInspectionToSQLite,
  fetchInspectionsFromSQLite,
  fetchInspectionDetailFromSQLite,
  fetchDashboardFromSQLite,
  fetchProductsFromSQLite,
  fetchProductDetailFromSQLite,
  fetchReportsFromSQLite,
  recordReportInSQLite,
  updateInspectionDeclarationsInSQLite,
  fetchAuditLogsFromSQLite,
  readLegacyLocalStorageBundle,
  clearMigratedLegacyBusinessStorage,
  migrateLegacyScansToSQLite,
  resolveBackendImageUrl,
} from '../compliance/pythonComplianceService.js';
import { getSessionToken, setSessionToken } from '../auth/sessionToken.js';
import { fetchServerSession, getCurrentUser } from '../auth/authService.js';
import { getUiPreferences, saveUiPreferences, UI_PREFERENCES_KEY } from '../preferences/uiPreferences.js';
import { isLegacyBrowserOcrDraft } from '../inspection/scanSessionService.js';
import { detectCategoryFromText } from '../ruleEngine/productCategories.js';
import { parseRealImageDeclarations } from '../ocr/realOcrParser.js';

let passed = 0;
async function test(name, fn) {
  try {
    await fn();
    passed += 1;
    console.log(`  PASS: ${name}`);
  } catch (err) {
    console.error(`  FAIL: ${name}`);
    console.error(err);
    process.exitCode = 1;
  }
}

console.log('Running Phase 10G Compliance & Persistence Unit Tests...');

await test('evaluateComplianceWithPython sends declarations & preserves manual/evidence fields', async () => {
  let capturedBody = null;
  const mockFetch = async (url, opts) => {
    assert.equal(url, 'http://127.0.0.1:5001/compliance/evaluate');
    assert.equal(opts.method, 'POST');
    capturedBody = JSON.parse(opts.body);
    return {
      ok: true,
      status: 200,
      async json() {
        return {
          overallStatus: 'NEEDS_REVIEW',
          complianceScore: 75,
          checks: [{ ruleId: 'REQ_01', status: 'PASS' }],
          summary: { pass: 1, fail: 0, review: 0, total: 1 },
        };
      },
    };
  };

  const result = await evaluateComplianceWithPython(
    {
      declarations: {
        productName: {
          value: 'Nutrela Soya Chunks',
          originalValue: 'Nutrels Soye',
          normalizedValue: 'Nutrela Soya Chunks',
          isManualEdit: true,
          sourceImageId: 'IMG-01',
        },
      },
      productCategory: 'FOOD_BEVERAGE',
    },
    { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch }
  );

  assert.equal(capturedBody.productCategory, 'FOOD_BEVERAGE');
  assert.equal(capturedBody.declarations.productName.originalValue, 'Nutrels Soye');
  assert.equal(capturedBody.declarations.productName.isManualEdit, true);
  assert.equal(result.overallStatus, 'NEEDS_REVIEW');
  assert.equal(result.complianceScore, 75);
});

await test('evaluateComplianceWithPython throws PythonBackendError on network failure (no silent JS fallback)', async () => {
  const mockFetch = async () => {
    throw new TypeError('Failed to fetch');
  };

  await assert.rejects(
    () =>
      evaluateComplianceWithPython(
        { declarations: { productName: { value: 'Test' } } },
        { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch }
      ),
    (err) => err instanceof PythonBackendError && err.code === 'NETWORK_ERROR'
  );
});

await test('persistInspectionToSQLite sends multipart FormData and resolves backend image URLs', async () => {
  let capturedFormData = null;
  const mockFetch = async (url, opts) => {
    assert.equal(url, 'http://127.0.0.1:5001/api/inspections');
    assert.equal(opts.method, 'POST');
    capturedFormData = opts.body;
    return {
      ok: true,
      status: 201,
      async json() {
        return {
          success: true,
          scan: { scanId: 'SCAN-1' },
          assessment: { assessmentId: 'ASM-1', overallStatus: 'COMPLIANT', complianceScore: 100 },
          images: [{ imageId: 'SCAN-1__IMG-01', url: '/api/images/SCAN-1__IMG-01' }],
        };
      },
    };
  };

  const blob = new Blob([new Uint8Array([137, 80, 78, 71])], { type: 'image/png' });
  const saved = await persistInspectionToSQLite(
    {
      scan: { scanId: 'SCAN-1', category: 'FOOD_BEVERAGE' },
      product: { productId: 'PRD-1', productName: 'Test Item' },
      images: [{ imageId: 'IMG-01', imageType: 'Front Label', fileName: 'front.png', file: blob }],
      declarations: { productName: { value: 'Test Item' } },
      assessment: { assessmentId: 'ASM-1', overallStatus: 'COMPLIANT', complianceScore: 100 },
    },
    { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch }
  );

  assert.ok(capturedFormData instanceof FormData);
  assert.ok(capturedFormData.get('metadata'));
  assert.ok(capturedFormData.get('image_IMG-01'));
  assert.equal(saved.images[0].url, 'http://127.0.0.1:5001/api/images/SCAN-1__IMG-01');
});

await test('A retried saved inspection recovers the exact existing report without another write', async () => {
  const calls = [];
  const mockFetch = async (url, opts) => {
    calls.push(opts.method);
    if (opts.method === 'POST') {
      return { ok: false, status: 409, async json() {
        return { code: 'DUPLICATE_INSPECTION', existingScanId: 'SCAN-RETRY', existingAssessmentId: 'ASM-RETRY' };
      } };
    }
    assert.ok(url.endsWith('/api/inspections/ASM-RETRY'));
    return { ok: true, status: 200, async json() {
      return { scan: { scanId: 'SCAN-RETRY' }, assessment: { assessmentId: 'ASM-RETRY' }, images: [] };
    } };
  };
  const result = await persistInspectionToSQLite({
    scan: { scanId: 'SCAN-RETRY' }, assessment: { assessmentId: 'ASM-RETRY' }
  }, { fetchImpl: mockFetch });
  assert.equal(result.recoveredExisting, true);
  assert.deepEqual(calls, ['POST', 'GET']);
});

await test('An unrelated duplicate ID is never recovered or redirected', async () => {
  let calls = 0;
  const mockFetch = async () => {
    calls += 1;
    return { ok: false, status: 409, async json() {
      return { code: 'DUPLICATE_INSPECTION', existingScanId: 'SCAN-OTHER', existingAssessmentId: 'ASM-OTHER' };
    } };
  };
  await assert.rejects(() => persistInspectionToSQLite({
    scan: { scanId: 'SCAN-RETRY' }, assessment: { assessmentId: 'ASM-RETRY' }
  }, { fetchImpl: mockFetch }), err => err.code === 'DUPLICATE_INSPECTION');
  assert.equal(calls, 1);
});

await test('fetchInspectionsFromSQLite and fetchInspectionDetailFromSQLite map SQLite payloads', async () => {
  const mockFetch = async (url) => {
    if (url.includes('/api/inspections/ASM-1')) {
      return {
        ok: true,
        status: 200,
        async json() {
          return {
            success: true,
            scan: { scanId: 'SCAN-1' },
            assessment: { assessmentId: 'ASM-1', overallStatus: 'COMPLIANT', complianceScore: 95 },
            images: [{ imageId: 'IMG-1', url: '/api/images/IMG-1' }],
            declarations: {},
          };
        },
      };
    }
    return {
      ok: true,
      status: 200,
      async json() {
        return {
          success: true,
          inspections: [{ scanId: 'SCAN-1', assessmentId: 'ASM-1', overallStatus: 'COMPLIANT' }],
        };
      },
    };
  };

  const list = await fetchInspectionsFromSQLite({}, { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch });
  assert.equal(list.length, 1);
  assert.equal(list[0].assessmentId, 'ASM-1');

  const detail = await fetchInspectionDetailFromSQLite('ASM-1', { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch });
  assert.equal(detail.images[0].url, 'http://127.0.0.1:5001/api/images/IMG-1');
  assert.equal(resolveBackendImageUrl('/api/images/X', 'http://127.0.0.1:5001'), 'http://127.0.0.1:5001/api/images/X');
});

await test('migrateLegacyScansToSQLite posts migration payload and returns summary', async () => {
  const mockFetch = async (url, opts) => {
    assert.equal(url, 'http://127.0.0.1:5001/api/migration/localstorage');
    const body = JSON.parse(opts.body);
    assert.equal(body.scans.length, 1);
    return {
      ok: true,
      status: 200,
      async json() {
        return { success: true, migratedScans: 1, skippedScans: 0 };
      },
    };
  };

  const res = await migrateLegacyScansToSQLite(
    { scans: [{ scanId: 'SCAN-OLD' }] },
    { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch }
  );
  assert.equal(res.migratedScans, 1);
});

await test('classifyBackendError separates 401 auth, 403 forbidden, 5xx server, and 0 network errors', async () => {
  const err401 = new PythonBackendError('Your session has expired.', { status: 401, code: 'SESSION_EXPIRED' });
  const c401 = classifyBackendError(err401);
  assert.equal(c401.kind, 'auth');
  assert.equal(c401.title, 'Session Expired');

  const err403 = new PythonBackendError('Forbidden', { status: 403, code: 'FORBIDDEN' });
  const c403 = classifyBackendError(err403);
  assert.equal(c403.kind, 'forbidden');

  const err503 = new PythonBackendError('Database down', { status: 503, code: 'DATABASE_UNAVAILABLE' });
  const c503 = classifyBackendError(err503);
  assert.equal(c503.kind, 'server');

  const errNet = new PythonBackendError('Unreachable', { status: 0, code: 'NETWORK_ERROR' });
  const cNet = classifyBackendError(errNet);
  assert.equal(cNet.kind, 'network');

  // 401 from fetchInspectionsFromSQLite clears token and throws PythonBackendError with status 401
  await assert.rejects(
    () =>
      fetchInspectionsFromSQLite(
        {},
        {
          baseUrl: 'http://127.0.0.1:5001',
          fetchImpl: async () => ({
            ok: false,
            status: 401,
            async json() {
              return { success: false, code: 'UNAUTHORIZED', error: 'Authentication required. Please sign in.' };
            },
          }),
        }
      ),
    (err) => err instanceof PythonBackendError && err.status === 401 && err.code === 'UNAUTHORIZED'
  );
  assert.equal(getSessionToken(), null);
});

await test('fetchServerSession never trusts stale localStorage in browser HTTP runtime when backend fails or returns 401', async () => {
  const store = new Map();
  const mockStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };
  const prevWindow = globalThis.window;
  const prevLocal = globalThis.localStorage;
  const prevSession = globalThis.sessionStorage;

  try {
    globalThis.localStorage = mockStorage;
    globalThis.sessionStorage = mockStorage;
    globalThis.window = { location: { protocol: 'https:' }, dispatchEvent: () => {} };

    mockStorage.setItem('netq_auth_user_v4', JSON.stringify({ uid: 'USR-1', role: 'INSPECTOR' }));
    setSessionToken('stale-token-123', true);

    // 1. Network error during cold start -> must return authenticated: false, backendReachable: false
    const offlineSession = await fetchServerSession(async () => {
      throw new Error('Failed to fetch');
    });
    assert.equal(offlineSession.authenticated, false);
    assert.equal(offlineSession.user, null);
    assert.equal(offlineSession.backendReachable, false);

    // 2. Backend 401 / unauthenticated response -> must clear stale user + token
    const unauthSession = await fetchServerSession(async () => ({
      ok: true,
      status: 200,
      async json() {
        return { authenticated: false, user: null, demoAuthEnabled: true };
      },
    }));
    assert.equal(unauthSession.authenticated, false);
    assert.equal(getCurrentUser(), null);
    assert.equal(getSessionToken(), null);
  } finally {
    globalThis.window = prevWindow;
    globalThis.localStorage = prevLocal;
    globalThis.sessionStorage = prevSession;
  }
});

await test('Phase 2 SQLite clients fetch dashboard, products, reports, audit logs, and persist declaration patches', async () => {
  const calls = [];
  const mockFetch = async (url, opts) => {
    calls.push({ url, method: opts.method, body: opts.body });
    if (url.endsWith('/api/dashboard')) {
      return { ok: true, status: 200, async json() { return { success: true, metrics: { totalInspections: 2 }, recentInspections: [], pendingReviews: [] }; } };
    }
    if (url.includes('/api/products/PRD-1')) {
      return { ok: true, status: 200, async json() { return { success: true, product: { productId: 'PRD-1', image: '/api/images/IMG-1' }, scans: [] }; } };
    }
    if (url.includes('/api/products')) {
      return { ok: true, status: 200, async json() { return { success: true, products: [{ productId: 'PRD-1', image: '/api/images/IMG-1' }] }; } };
    }
    if (url.includes('/api/reports') && opts.method === 'POST') {
      return { ok: true, status: 201, async json() { return { success: true, report: { reportId: 'RPT-1' } }; } };
    }
    if (url.includes('/api/reports')) {
      return { ok: true, status: 200, async json() { return { success: true, inspections: [], generatedReports: [], generatedCount: 1 }; } };
    }
    if (url.includes('/api/inspections/SCAN-1/declarations')) {
      return { ok: true, status: 200, async json() { return { success: true, images: [{ imageId: 'IMG-1', url: '/api/images/IMG-1' }], declarations: { netQuantity: { value: '500 g' } } }; } };
    }
    if (url.includes('/api/audit-logs')) {
      return { ok: true, status: 200, async json() { return { success: true, logs: [{ auditId: 'AUD-1' }] }; } };
    }
    throw new Error(`Unexpected URL ${url}`);
  };

  const dash = await fetchDashboardFromSQLite({ baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch });
  assert.equal(dash.metrics.totalInspections, 2);

  const prods = await fetchProductsFromSQLite({ search: 'PRD' }, { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch });
  assert.equal(prods[0].image, 'http://127.0.0.1:5001/api/images/IMG-1');

  const pDetail = await fetchProductDetailFromSQLite('PRD-1', { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch });
  assert.equal(pDetail.product.image, 'http://127.0.0.1:5001/api/images/IMG-1');

  const rptList = await fetchReportsFromSQLite({}, { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch });
  assert.equal(rptList.generatedCount, 1);

  const rptCreated = await recordReportInSQLite({ scanId: 'SCAN-1' }, { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch });
  assert.equal(rptCreated.report.reportId, 'RPT-1');

  const patched = await updateInspectionDeclarationsInSQLite('SCAN-1', { declarations: { netQuantity: { value: '500 g' } } }, { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch });
  assert.equal(patched.declarations.netQuantity.value, '500 g');

  const logs = await fetchAuditLogsFromSQLite({ action: 'ALL' }, { baseUrl: 'http://127.0.0.1:5001', fetchImpl: mockFetch });
  assert.equal(logs[0].auditId, 'AUD-1');
  assert.equal(calls.length, 7);
});

await test('clearMigratedLegacyBusinessStorage removes legacy business keys while keeping UI & auth keys', async () => {
  const store = new Map([
    ['netq_db_products_v4', JSON.stringify([{ productId: 'P1' }])],
    ['netq_db_scans_v4', JSON.stringify([{ scanId: 'S1' }])],
    ['netq_db_assessments_v4', JSON.stringify([{ assessmentId: 'A1' }])],
    ['netq_db_reports_v4', JSON.stringify([{ reportId: 'R1' }])],
    ['netq_db_evidence_v4', JSON.stringify([{ id: 'E1' }])],
    ['netq_audit_logs_v4', JSON.stringify([{ auditId: 'AUD-1' }])],
    ['netq_theme', 'dark'],
    ['netq_auth_token_v1', 'keep-token'],
  ]);
  const prevLocal = globalThis.localStorage;
  try {
    globalThis.localStorage = {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k),
    };
    const bundle = readLegacyLocalStorageBundle();
    assert.equal(bundle.products.length, 1);
    assert.equal(bundle.scans.length, 1);
    assert.equal(bundle.reports.length, 1);
    clearMigratedLegacyBusinessStorage();
    assert.equal(store.has('netq_db_scans_v4'), false);
    assert.equal(store.has('netq_db_products_v4'), false);
    assert.equal(store.has('netq_audit_logs_v4'), false);
    assert.equal(store.get('netq_theme'), 'dark');
    assert.equal(store.get('netq_auth_token_v1'), 'keep-token');
  } finally {
    globalThis.localStorage = prevLocal;
  }
});

await test('Phase 3 UI preferences persist across reads without storing secrets', async () => {
  const store = new Map();
  const prevWindow = globalThis.window;
  const prevLocal = globalThis.localStorage;
  try {
    globalThis.window = {
      localStorage: {
        getItem: (k) => (store.has(k) ? store.get(k) : null),
        setItem: (k, v) => store.set(k, String(v)),
      },
    };
    globalThis.localStorage = globalThis.window.localStorage;
    assert.deepEqual(getUiPreferences(), { defaultOcrEngine: 'python_opencv', nonComplianceAlerts: true });
    // A pre-existing browser mode preference must be migrated without
    // changing the user's notification preference.
    store.set(UI_PREFERENCES_KEY, JSON.stringify({ defaultOcrEngine: 'browser_js', nonComplianceAlerts: false }));
    const reloaded = getUiPreferences();
    assert.equal(reloaded.defaultOcrEngine, 'python_opencv');
    assert.equal(JSON.parse(store.get(UI_PREFERENCES_KEY)).defaultOcrEngine, 'python_opencv');
    assert.equal(saveUiPreferences({ defaultOcrEngine: 'tesseract', nonComplianceAlerts: false }).defaultOcrEngine, 'python_opencv');
    assert.equal(reloaded.nonComplianceAlerts, false);
    assert.ok(store.has(UI_PREFERENCES_KEY));
  } finally {
    globalThis.window = prevWindow;
    globalThis.localStorage = prevLocal;
  }
});

await test('Old Canvas drafts require a fresh scan but Python and demo drafts are retained', () => {
  const legacy = { labelImages: [{ isDemoPreset: false }], fusionResult: { unifiedData: {
    productName: { value: 'Other variant', sources: [{ imageId: 'B' }] }
  } } };
  assert.equal(isLegacyBrowserOcrDraft(legacy), true);
  assert.equal(isLegacyBrowserOcrDraft({ ...legacy, fusionResult: { unifiedData: {
    productName: { value: 'Product', canonicalValue: null }
  } } }), false);
  assert.equal(isLegacyBrowserOcrDraft({ ...legacy, labelImages: [{ isDemoPreset: true }] }), false);
  assert.equal(isLegacyBrowserOcrDraft({ ...legacy, fusionResult: null }), false);
});

await test('Phase 3 IMPORTED category detection & JS parser handle batch, import dates, 1 N, and multiline addresses', async () => {
  const impCat = detectCategoryFromText(
    'Imported & Marketed by: VoltEdge India Pvt Ltd\nCountry of Origin: Malaysia\nNet Quantity: 1 N',
    'VoltEdge Electric Kettle 1.5L'
  );
  assert.equal(impCat.id, 'IMPORTED');

  const parsed = parseRealImageDeclarations(
    'GlowPure Herbal Face Cream\nNet Volume: 100 ml\nBatch No: GP-402\nPkg. Date: 10/2026\nUse Before: 09/2028\nMRP: Rs. 299.00 (Incl. of all taxes)\nManufactured by: GlowPure Botanics Pvt Ltd,\n\nPlot 14, Hadapsar, Pune-411001, Maharashtra'
  );
  assert.equal(parsed.batchNumber.value, 'Batch No: GP-402');
  assert.equal(parsed.manufactureDate.value, '10/2026');
  assert.equal(parsed.expiryDate.value, '09/2028');
  assert.ok(parsed.manufacturer.value.includes('Pune-411001'));
});

console.log(`\nPhase 10G Tests Complete: ${passed}/14 passed.`);
