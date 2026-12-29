// ============================================================
// NetQ Check — Phase 7B.2 Vendor Chunk Deferral Test Suite
// Verifies function-based manualChunks, deferred heavy vendors
// (recharts, jspdf, react-dropzone), and dynamic PDF generation.
// ============================================================

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { generatePDFReport } from '../reportService.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const projectRoot = path.resolve(__dirname, '../../../');

export async function runPhase7B2Tests() {
  console.log('\n============================================================');
  console.log(' NetQ Check — Phase 7B.2 Vendor Chunk Deferral Test Suite');
  console.log('============================================================\n');

  let passed = 0;
  let failed = 0;

  function test(name, fn) {
    try {
      fn();
      console.log(`  ✓ PASS: ${name}`);
      passed++;
    } catch (err) {
      console.error(`  ✗ FAIL: ${name}`);
      console.error(`    ${err.message}`);
      failed++;
    }
  }

  async function asyncTest(name, fn) {
    try {
      await fn();
      console.log(`  ✓ PASS: ${name}`);
      passed++;
    } catch (err) {
      console.error(`  ✗ FAIL: ${name}`);
      console.error(`    ${err.message}`);
      failed++;
    }
  }

  const viteConfigPath = path.join(projectRoot, 'vite.config.js');
  const viteConfigContent = fs.readFileSync(viteConfigPath, 'utf8');

  // ------------------------------------------------------------
  // [1] Testing Function-Based manualChunks & Vendor Isolation
  // ------------------------------------------------------------
  console.log('[1] Testing Function-Based manualChunks & Vendor Isolation in vite.config.js');

  test('vite.config.js implements function-based manualChunks(id)', () => {
    assert(viteConfigContent.includes('manualChunks(id)'), 'manualChunks is declared as a function accepting module id');
  });

  test('manualChunks normalizes Windows backslashes to forward slashes', () => {
    assert(viteConfigContent.includes('.replace(/\\\\/g, \'/\')'), 'Module ID path normalizes Windows backslashes');
  });

  test('manualChunks assigns React core and JSX runtime to vendor-react', () => {
    assert(viteConfigContent.includes("normalizedId.includes('/node_modules/react/')"), 'react core & jsx-runtime mapped to vendor-react');
    assert(viteConfigContent.includes("normalizedId.includes('/node_modules/react-dom/')"), 'react-dom mapped to vendor-react');
    assert(viteConfigContent.includes("normalizedId.includes('/node_modules/react-router-dom/')"), 'react-router-dom mapped to vendor-react');
    assert(viteConfigContent.includes("normalizedId.includes('/node_modules/scheduler/')"), 'scheduler mapped to vendor-react');
    assert(viteConfigContent.includes("return 'vendor-react'"), 'Returns vendor-react chunk name');
  });

  test('manualChunks preserves vendor-ui for lucide-react, react-hot-toast, and headlessui', () => {
    assert(viteConfigContent.includes("normalizedId.includes('/node_modules/lucide-react/')"), 'lucide-react mapped to vendor-ui');
    assert(viteConfigContent.includes("normalizedId.includes('/node_modules/react-hot-toast/')"), 'react-hot-toast mapped to vendor-ui');
    assert(viteConfigContent.includes("normalizedId.includes('/node_modules/@headlessui/')"), '@headlessui mapped to vendor-ui');
    assert(viteConfigContent.includes("return 'vendor-ui'"), 'Returns vendor-ui chunk name');
  });

  test('manualChunks preserves vendor-date for date-fns', () => {
    assert(viteConfigContent.includes("normalizedId.includes('/node_modules/date-fns/')"), 'date-fns mapped to vendor-date');
    assert(viteConfigContent.includes("return 'vendor-date'"), 'Returns vendor-date chunk name');
  });

  test('manualChunks does NOT statically assign recharts, jspdf, or react-dropzone', () => {
    assert(!viteConfigContent.includes("'vendor-charts'"), 'vendor-charts is not statically declared in manualChunks');
    assert(!viteConfigContent.includes("'vendor-pdf'"), 'vendor-pdf is not statically declared in manualChunks');
    assert(!viteConfigContent.includes("'vendor-dropzone'"), 'vendor-dropzone is not statically declared in manualChunks');
  });

  test('manualChunks returns undefined for non-node_modules and virtual modules', () => {
    assert(viteConfigContent.includes("if (!normalizedId.includes('/node_modules/'))"), 'Virtual and app modules return undefined');
  });

  // ------------------------------------------------------------
  // [2] Testing Route-Bound Dependency Isolation
  // ------------------------------------------------------------
  console.log('\n[2] Testing Route-Bound Dependency Isolation');

  test('Public pages (LandingPage, LoginPage, ComplianceRulesPublic) do NOT import recharts', () => {
    const landing = fs.readFileSync(path.join(projectRoot, 'src/pages/LandingPage.jsx'), 'utf8');
    const login = fs.readFileSync(path.join(projectRoot, 'src/pages/LoginPage.jsx'), 'utf8');
    const rules = fs.readFileSync(path.join(projectRoot, 'src/pages/ComplianceRulesPublic.jsx'), 'utf8');
    assert(!landing.includes('recharts'), 'LandingPage does not import recharts');
    assert(!login.includes('recharts'), 'LoginPage does not import recharts');
    assert(!rules.includes('recharts'), 'ComplianceRulesPublic does not import recharts');
  });

  test('Public pages do NOT import react-dropzone', () => {
    const landing = fs.readFileSync(path.join(projectRoot, 'src/pages/LandingPage.jsx'), 'utf8');
    const login = fs.readFileSync(path.join(projectRoot, 'src/pages/LoginPage.jsx'), 'utf8');
    const rules = fs.readFileSync(path.join(projectRoot, 'src/pages/ComplianceRulesPublic.jsx'), 'utf8');
    assert(!landing.includes('react-dropzone'), 'LandingPage does not import react-dropzone');
    assert(!login.includes('react-dropzone'), 'LoginPage does not import react-dropzone');
    assert(!rules.includes('react-dropzone'), 'ComplianceRulesPublic does not import react-dropzone');
  });

  test('Public pages and App.jsx do NOT import jspdf', () => {
    const app = fs.readFileSync(path.join(projectRoot, 'src/App.jsx'), 'utf8');
    const landing = fs.readFileSync(path.join(projectRoot, 'src/pages/LandingPage.jsx'), 'utf8');
    assert(!app.includes('jspdf'), 'App.jsx does not import jspdf');
    assert(!landing.includes('jspdf'), 'LandingPage does not import jspdf');
  });

  test('Dashboard is lazy-loaded and recharts is not leaked into entry or dashboard bundles', () => {
    const app = fs.readFileSync(path.join(projectRoot, 'src/App.jsx'), 'utf8');
    assert(app.includes("const Dashboard = lazy(() => import('./pages/Dashboard'))"), 'Dashboard is lazy loaded');
    assert(!app.includes("from 'recharts'"), 'App.jsx does not import recharts');
    const dashboard = fs.readFileSync(path.join(projectRoot, 'src/pages/Dashboard.jsx'), 'utf8');
    assert(!dashboard.includes("from 'recharts'"), 'Dashboard no longer bundles decorative recharts');
  });

  test('ScanProduct is lazy-loaded and remains the sole consumer of react-dropzone via UploadBox', () => {
    const app = fs.readFileSync(path.join(projectRoot, 'src/App.jsx'), 'utf8');
    assert(app.includes("const ScanProduct = lazy(() => import('./pages/ScanProduct'))"), 'ScanProduct is lazy loaded');
    const uploadBox = fs.readFileSync(path.join(projectRoot, 'src/components/ui/UploadBox.jsx'), 'utf8');
    assert(uploadBox.includes("from 'react-dropzone'"), 'UploadBox imports react-dropzone');
  });

  // ------------------------------------------------------------
  // [3] Testing Deferred Dynamic jsPDF in reportService.js
  // ------------------------------------------------------------
  console.log('\n[3] Testing Deferred Dynamic jsPDF in reportService.js');

  test('reportService.js does not contain static top-level import of jspdf', () => {
    const reportServiceContent = fs.readFileSync(path.join(projectRoot, 'src/services/reportService.js'), 'utf8');
    const topLevelImportRegex = /^import\s+.*from\s+['"]jspdf['"];?/m;
    assert(!topLevelImportRegex.test(reportServiceContent), 'reportService.js has NO static top-level import of jspdf');
  });

  test('reportService.js loads jsPDF via dynamic import inside generatePDFReport', () => {
    const reportServiceContent = fs.readFileSync(path.join(projectRoot, 'src/services/reportService.js'), 'utf8');
    assert(reportServiceContent.includes("import('jspdf')"), "reportService.js includes dynamic import('jspdf')");
  });

  test('reportService.js handles both default and named jsPDF export structures', () => {
    const reportServiceContent = fs.readFileSync(path.join(projectRoot, 'src/services/reportService.js'), 'utf8');
    assert(reportServiceContent.includes('jsPDFModule.jsPDF') || reportServiceContent.includes('jsPDFModule.default'), 'reportService handles ESM/CJS export structure');
  });

  test('reportService.js includes error handling for dynamic import failures', () => {
    const reportServiceContent = fs.readFileSync(path.join(projectRoot, 'src/services/reportService.js'), 'utf8');
    assert(reportServiceContent.includes('catch (err)'), 'reportService handles dynamic import errors gracefully');
    assert(reportServiceContent.includes('Unable to initialize PDF generation service'), 'User-friendly error message provided on failure');
  });

  // ------------------------------------------------------------
  // [4] Testing PDF Generation Functional Execution & Contract Integrity
  // ------------------------------------------------------------
  console.log('\n[4] Testing PDF Generation Functional Execution & Contract Integrity');

  await asyncTest('generatePDFReport instantiates dynamically and generates a valid report filename', async () => {
    const mockReportData = {
      scan: { id: 'SCN-TEST-7B2', scanId: 'SCN-TEST-7B2', category: 'FOOD_AND_BEVERAGES' },
      extractedData: {
        productName: 'Organic Whole Wheat Flour',
        netQuantity: '5 kg',
        mrp: '₹275.00',
        manufacturerName: 'NetQ Foods Pvt Ltd',
      },
      complianceResults: [
        { ruleId: 'R-01', ruleName: 'MRP Declaration', status: 'PASS', details: 'MRP correctly specified' },
        { ruleId: 'R-02', ruleName: 'Net Quantity Declaration', status: 'PASS', details: 'Net quantity conforms to standard units' },
      ],
      summary: { total: 2, pass: 2, fail: 0, review: 0 },
      overallStatus: 'COMPLIANT',
      audit: { assessmentId: 'ASM-TEST-7B2' },
    };

    try {
      const filename = await generatePDFReport(mockReportData);
      assert(typeof filename === 'string', 'generatePDFReport returns a string');
      assert(filename.endsWith('.pdf'), 'generatePDFReport returns a .pdf filename');
      assert(filename.includes('SCN-TEST-7B2'), 'filename includes the scan identifier');
    } finally {
      const generatedFile = path.join(projectRoot, 'NetQCheck_ScreeningReport_SCN-TEST-7B2.pdf');
      if (fs.existsSync(generatedFile)) {
        try { fs.unlinkSync(generatedFile); } catch { /* best-effort cleanup; failure is non-fatal */ }
      }
    }
  });

  test('All report-generating pages preserve existing generatePDFReport import signature', () => {
    const complianceResult = fs.readFileSync(path.join(projectRoot, 'src/pages/ComplianceResult.jsx'), 'utf8');
    const reportsPage = fs.readFileSync(path.join(projectRoot, 'src/pages/Reports.jsx'), 'utf8');
    const scanHistory = fs.readFileSync(path.join(projectRoot, 'src/pages/ScanHistory.jsx'), 'utf8');

    assert(complianceResult.includes("import { generatePDFReport } from '../services/reportService'"), 'ComplianceResult imports generatePDFReport');
    assert(reportsPage.includes("import { generatePDFReport } from '../services/reportService'"), 'Reports imports generatePDFReport');
    assert(scanHistory.includes("import { generatePDFReport } from '../services/reportService'"), 'ScanHistory imports generatePDFReport');
  });

  // ------------------------------------------------------------
  // Summary
  // ------------------------------------------------------------
  console.log('\n============================================================');
  console.log(` Phase 7B.2 Test Results: ${passed} Passed, ${failed} Failed`);
  console.log('============================================================\n');

  if (failed > 0) {
    throw new Error(`Phase 7B.2 test suite failed with ${failed} failure(s)`);
  }

  return { passed, failed };
}

// Auto-run when executed directly via Node.js
if (process.argv[1] && process.argv[1].endsWith('phase7b2.test.js')) {
  runPhase7B2Tests().catch(err => {
    console.error(err);
    process.exit(1);
  });
}
