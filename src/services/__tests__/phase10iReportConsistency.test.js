// ============================================================
// NetQ Check — Phase 10I PDF Summary / Checklist Consistency Tests
// Ensures persisted declarations (including records without raw .value),
// missing fields, rejected noise ("LDEN YELLOW"), partial emails,
// and manual edits match identically across Product Summary & Checklist.
// ============================================================

import assert from 'node:assert/strict';
import zlib from 'node:zlib';
import {
  buildUnifiedPdfDeclarations,
  createPDFReportDocument,
  formatPdfDeclarationValue,
} from '../reportService.js';

function extractReadableTextFromPdfBuffer(pdfBuffer) {
  const raw = pdfBuffer.toString('latin1');
  let combined = raw;
  const streamRegex = /stream\r?\n([\s\S]*?)\r?\nendstream/g;
  let match;
  while ((match = streamRegex.exec(raw)) !== null) {
    const chunk = Buffer.from(match[1], 'latin1');
    try {
      combined += '\n' + zlib.inflateSync(chunk).toString('latin1');
    } catch (_) {
      combined += '\n' + chunk.toString('latin1');
    }
  }
  return combined.replace(/\\\(/g, '(').replace(/\\\)/g, ')');
}

let passed = 0;
let failed = 0;

async function test(name, fn) {
  try {
    await fn();
    passed += 1;
    console.log(`  ✓ PASS: ${name}`);
  } catch (err) {
    failed += 1;
    console.error(`  ✗ FAIL: ${name}\n    ${err.message}`);
    process.exitCode = 1;
  }
}

console.log('\n--- Running Phase 10I PDF Summary / Checklist Consistency Tests ---');

await test('1. formatPdfDeclarationValue handles SQLite declarations lacking .value', () => {
  assert.equal(
    formatPdfDeclarationValue({
      rawValue: '200g',
      normalizedValue: '200 g',
      confidence: 0.95,
      status: 'DETECTED',
      manualVerificationRequired: false,
      rejectedAsNoise: false,
    }),
    '200 g [Verified]'
  );

  assert.equal(
    formatPdfDeclarationValue({
      rawValue: 'care@everest',
      normalizedValue: 'care@everest',
      confidence: 0.55,
      status: 'NEEDS_REVIEW',
      manualVerificationRequired: true,
      rejectedAsNoise: false,
    }),
    'care@everest [Needs Manual Review]'
  );

  assert.equal(
    formatPdfDeclarationValue({
      rawValue: null,
      normalizedValue: null,
      originalValue: 'LDEN YELLOW',
      confidence: 0,
      status: 'REJECTED_NOISE',
      rejectedAsNoise: true,
    }),
    'Not Detected (Rejected OCR Noise)'
  );
});

await test('2. Product Summary and Detailed Checklist agree on persisted 200 g, partial email, and rejected LDEN YELLOW', async () => {
  // Simulates reloaded SQLite payload (where .value might be omitted or normalizedData lives on assessment/checks)
  const extractedData = {
    productName: {
      rawValue: null,
      normalizedValue: null,
      originalValue: 'LDEN YELLOW',
      status: 'REJECTED_NOISE',
      rejectedAsNoise: true,
      confidence: 0,
    },
    netQuantity: {
      rawValue: '200g',
      normalizedValue: '200 g',
      status: 'DETECTED',
      confidence: 0.95,
    },
    consumerCare: {
      rawValue: 'care@everest',
      normalizedValue: 'care@everest',
      status: 'NEEDS_REVIEW',
      manualVerificationRequired: true,
      confidence: 0.55,
    },
  };

  const complianceResults = [
    {
      ruleId: 'REQ_01',
      requirementName: 'Manufacturer / Packer / Importer',
      dataKey: 'manufacturer',
      status: 'FAIL',
      extractedValue: null,
      normalizedValue: null,
    },
    {
      ruleId: 'REQ_02',
      requirementName: 'Common / Generic Product Name',
      dataKey: 'productName',
      status: 'FAIL',
      rejectedAsNoise: true,
      extractedValue: null,
      normalizedValue: null,
    },
    {
      ruleId: 'REQ_03',
      requirementName: 'Net Quantity in Standard Units',
      dataKey: 'netQuantity',
      status: 'PASS',
      extractedValue: '200 g',
      normalizedValue: '200 g',
      confidence: 0.95,
    },
    {
      ruleId: 'REQ_04',
      requirementName: 'Maximum Retail Price (MRP)',
      dataKey: 'mrp',
      status: 'FAIL',
      extractedValue: null,
      normalizedValue: null,
    },
    {
      ruleId: 'REQ_06',
      requirementName: 'Consumer Care Contact',
      dataKey: 'consumerCare',
      status: 'FAIL',
      extractedValue: 'care@everest',
      normalizedValue: 'care@everest',
      manualVerificationRequired: true,
      confidence: 0.55,
    },
  ];

  const unified = buildUnifiedPdfDeclarations({ extractedData, complianceResults });
  assert.equal(unified.netQuantity.value, '200 g');
  assert.equal(unified.productName.rejectedAsNoise, true);
  assert.equal(unified.consumerCare.value, 'care@everest');
  assert.equal(unified.consumerCare.manualVerificationRequired, true);
  assert.equal(unified.mrp.value, null);

  const { pdf, filename } = await createPDFReportDocument({
    scan: { scanId: 'SCAN-CONSISTENCY-01' },
    extractedData,
    complianceResults,
    summary: { applicable: 5, pass: 1, fail: 4, review: 0 },
    overallStatus: 'NON_COMPLIANT',
    category: { name: 'Food & Grocery' },
    audit: { assessmentId: 'ASM-CONSISTENCY-01', ruleSetVersion: 'PC_RULES_2011_V1' },
  });

  assert.equal(filename, 'NetQCheck_ScreeningReport_SCAN-CONSISTENCY-01.pdf');
  const pdfText = extractReadableTextFromPdfBuffer(Buffer.from(pdf.output('arraybuffer')));
  assert(pdfText.includes('200 g [Verified]'), 'Summary must include Net Quantity 200 g [Verified]');
  assert(pdfText.includes('care@everest [Needs Manual Review]'), 'Summary must include partial email flagged for review');
  assert(pdfText.includes('Not Detected (Rejected OCR Noise)'), 'Rejected LDEN YELLOW marked as Rejected OCR Noise');
  assert(!pdfText.includes('LDEN YELLOW'), 'Raw rejected garbage LDEN YELLOW must not appear as valid name');
  assert(pdfText.includes('Missing / Not Detected'), 'Missing fields remain Missing / Not Detected');
});

await test('3. Manual correction propagates through summary & checklist in PDF', async () => {
  const complianceResults = [
    {
      ruleId: 'REQ_02',
      requirementName: 'Common / Generic Product Name',
      dataKey: 'productName',
      status: 'PASS',
      extractedValue: 'Everest Turmeric Powder',
      normalizedValue: 'Everest Turmeric Powder',
      manualOverride: true,
      manualVerificationRequired: false,
      confidence: 0.9,
    },
  ];
  const { pdf } = await createPDFReportDocument({
    scan: { scanId: 'SCAN-MANUAL-01' },
    extractedData: {
      productName: {
        value: 'Everest Turmeric Powder',
        normalizedValue: 'Everest Turmeric Powder',
        originalValue: 'LDEN YELLOW',
        isManualEdit: true,
        manualOverride: true,
        manualVerificationRequired: false,
        confidence: 0.9,
      },
    },
    complianceResults,
    summary: { applicable: 1, pass: 1, fail: 0, review: 0 },
    overallStatus: 'COMPLIANT',
    category: { name: 'Food & Grocery' },
    audit: { assessmentId: 'ASM-MANUAL-01', ruleSetVersion: 'PC_RULES_2011_V1' },
  });

  const pdfText = extractReadableTextFromPdfBuffer(Buffer.from(pdf.output('arraybuffer')));
  assert(pdfText.includes('Everest Turmeric Powder [Verified]'));
});

console.log(`Phase 10I Results: ${passed}/${passed + failed} Passed`);
