/**
 * Phase 10G Frontend Unit Tests: Python Compliance & SQLite Persistence Service
 * Run with: node src/services/__tests__/phase10gCompliancePersistence.test.js
 */

import assert from 'node:assert/strict';
import {
  PythonBackendError,
  evaluateComplianceWithPython,
  persistInspectionToSQLite,
  fetchInspectionsFromSQLite,
  fetchInspectionDetailFromSQLite,
  migrateLegacyScansToSQLite,
  resolveBackendImageUrl,
} from '../compliance/pythonComplianceService.js';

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

console.log(`\nPhase 10G Tests Complete: ${passed}/5 passed.`);
