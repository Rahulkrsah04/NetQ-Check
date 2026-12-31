// ============================================================
// NetQ Check — Phase 7B.3.4.14.3 Brand Review Visibility &
// Actual PDF Content Verification Suite
// ============================================================

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import zlib from 'zlib';
import { fileURLToPath } from 'url';
import {
  fuseMultiImageScan,
  resolveDeclarationDisplayState,
} from '../inspection/dataFusionService.js';
import { runComplianceCheck } from '../complianceEngine.js';
import { createPDFReportDocument } from '../reportService.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const projectRoot = path.resolve(__dirname, '../../../');

function extractReadableTextFromPdfBuffer(pdfBuffer) {
  const raw = pdfBuffer.toString('latin1');
  let combined = raw;
  const streamRegex = /stream\r?\n([\s\S]*?)\r?\nendstream/g;
  let match;
  while ((match = streamRegex.exec(raw)) !== null) {
    const chunk = Buffer.from(match[1], 'latin1');
    try {
      combined += '\n' + zlib.inflateSync(chunk).toString('latin1');
    } catch {
      combined += '\n' + chunk.toString('latin1');
    }
  }
  return combined.replace(/\\\(/g, '(').replace(/\\\)/g, ')');
}

export async function runPhase7B3_4_14_3Tests() {
  let passed = 0;
  let failed = 0;

  async function runTest(name, fn) {
    try {
      await fn();
      console.log(`  ✓ ${name}`);
      passed++;
    } catch (err) {
      console.error(`  ✕ ${name}`);
      console.error(`    ${err.message}`);
      failed++;
    }
  }

  console.log('\n--- Running Phase 7B.3.4.14.3 Brand Visibility & PDF Content Tests ---');

  await runTest('1. ScanProduct.jsx includes brand in FIELD_LABELS and distinguishes Rejected Noise', () => {
    const src = fs.readFileSync(path.join(projectRoot, 'src/pages/ScanProduct.jsx'), 'utf8');
    assert(src.includes("brand: 'Brand'"), 'FIELD_LABELS includes brand');
    assert(src.includes('Rejected Noise'), 'ScanProduct renders Rejected Noise status');
  });

  await runTest('2. Brand "Lhe" (0.75 conf, manualVerificationRequired: true) shows Detected and preserves source attribution and parser review flag', () => {
    const fused = fuseMultiImageScan([
      {
        imageId: 'IMG-BENCH-002-F_90',
        imageType: 'Front Label',
        extractedData: {
          brand: {
            value: 'Lhe',
            confidence: 0.75,
            manualVerificationRequired: true,
          },
        },
      },
    ]);

    assert.strictEqual(fused.unifiedData.brand.value, 'Lhe');
    assert.strictEqual(fused.unifiedData.brand.sourceImageId, 'IMG-BENCH-002-F_90');
    assert.strictEqual(fused.unifiedData.brand.sourceImageType, 'Front Label');

    const uiState = resolveDeclarationDisplayState(fused.unifiedData.brand, undefined);
    assert.strictEqual(uiState.displayVal, 'Lhe');
    assert.strictEqual(uiState.conf, 0.75);
    assert.strictEqual(uiState.needsManualReview, false);
    assert.strictEqual(uiState.verificationStatus, 'DETECTED');
    assert.strictEqual(uiState.manualVerificationRequired, true);
  });

  await runTest('3. Manual brand correction clears review flag and passes compliance', () => {
    const fusedBrand = {
      value: 'Lhe',
      confidence: 0.75,
      manualVerificationRequired: true,
      sourceImageId: 'IMG-BENCH-002-F_90',
      sourceImageType: 'Front Label',
    };
    const editedBrand = {
      ...fusedBrand,
      value: 'Everest',
      confidence: 0.85,
      manualVerificationRequired: false,
    };

    const uiState = resolveDeclarationDisplayState(fusedBrand, editedBrand);
    assert.strictEqual(uiState.displayVal, 'Everest');
    assert.strictEqual(uiState.conf, 0.85);
    assert.strictEqual(uiState.needsManualReview, false);

    const compliance = runComplianceCheck({
      extractedData: {
        productName: { value: 'Everest Turmeric Powder', confidence: 0.90, manualVerificationRequired: false },
        brand: editedBrand,
        netQuantity: { value: '200 g', confidence: 0.95 },
        mrp: { value: '₹100.00 (Inclusive of all taxes)', confidence: 0.95 },
        manufacturer: { value: 'Everest Food Products Pvt. Ltd., Mumbai 400089', confidence: 0.90 },
        manufactureDate: { value: '09/2026', confidence: 0.90 },
        consumerCare: { value: 'Helpline: 1800-123-4567, email: customercare@everestspices.com', confidence: 0.90 },
        unitSalePrice: { value: 'Rs. 500 per kg', confidence: 0.90 },
        batchNumber: { value: 'B.No. P090779219', confidence: 0.90 },
      },
      productCategory: 'FOOD_GROCERY',
    });
    assert.strictEqual(compliance.overallStatus, 'COMPLIANT');
  });

  await runTest('4. Actual generated PDF content distinguishes verified, manual review, rejected noise, and missing declarations', async () => {
    const extractedData = {
      productName: { value: 'Everest Turmeric Powder', confidence: 0.92, manualVerificationRequired: false },
      brand: { value: 'Lhe', confidence: 0.75, manualVerificationRequired: true },
      netQuantity: { value: '200 g', confidence: 0.96 },
      mrp: { value: null, confidence: 0 },
      manufacturer: { value: null, confidence: 0, rejectedAsNoise: true, originalValue: 'pes === IN INDIA' },
      manufactureDate: { value: null, confidence: 0 },
      consumerCare: { value: 'customercare@everestspices.com', confidence: 0.85 },
      countryOfOrigin: { value: null, confidence: 0 },
    };

    const compliance = runComplianceCheck({ extractedData, productCategory: 'FOOD_GROCERY' });
    const { pdf, filename } = await createPDFReportDocument({
      scan: { id: 'TEST-PDF-01' },
      extractedData,
      complianceResults: compliance.checks,
      summary: compliance.summary,
      overallStatus: compliance.overallStatus,
      category: { name: 'Food & Grocery' },
      audit: { assessmentId: 'ASM-TEST-01', ruleSetVersion: 'PC_RULES_2011_V1' },
    });

    assert(filename.endsWith('.pdf'));
    const pdfBytes = Buffer.from(pdf.output('arraybuffer'));
    assert.strictEqual(pdfBytes.slice(0, 5).toString('ascii'), '%PDF-');

    const pdfText = extractReadableTextFromPdfBuffer(pdfBytes);
    assert(pdfText.includes('Everest Turmeric Powder [Verified]'), 'PDF includes verified Product Name');
    assert(pdfText.includes('Lhe [Needs Manual Review]'), 'PDF includes unverified Brand');
    assert(!pdfText.includes('Lhe [Verified]'), 'PDF must never label Lhe as Verified');
    assert(pdfText.includes('Not Detected (Rejected OCR Noise)'), 'PDF identifies rejected OCR noise');
    assert(pdfText.includes('Missing / Not Detected'), 'PDF identifies missing declarations');

    // Manually corrected brand in PDF becomes [Verified]
    const { pdf: correctedPdf } = await createPDFReportDocument({
      scan: { id: 'TEST-PDF-02' },
      extractedData: {
        ...extractedData,
        brand: { value: 'Everest', confidence: 0.85, manualVerificationRequired: false },
      },
      complianceResults: compliance.checks,
      summary: compliance.summary,
      overallStatus: compliance.overallStatus,
      category: { name: 'Food & Grocery' },
      audit: { assessmentId: 'ASM-TEST-02', ruleSetVersion: 'PC_RULES_2011_V1' },
    });
    const correctedText = extractReadableTextFromPdfBuffer(Buffer.from(correctedPdf.output('arraybuffer')));
    assert(correctedText.includes('Everest [Verified]'), 'PDF labels manually corrected Brand as Verified');
  });

  console.log(`Phase 7B.3.4.14.3 Results: ${passed}/${passed + failed} Passed`);
  return { passed, failed };
}

if (process.argv[1] && process.argv[1].endsWith('phase7b3_4_14_3.test.js')) {
  runPhase7B3_4_14_3Tests().then(({ failed }) => {
    process.exit(failed > 0 ? 1 : 0);
  });
}
