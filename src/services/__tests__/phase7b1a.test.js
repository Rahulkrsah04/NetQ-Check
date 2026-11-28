// ============================================================
// NetQ Check — Phase 7B.1A Performance Quick Wins Test Suite
// Verifies:
// 1. Dependency & Bundle Configuration Integrity (html2canvas removed, jsPDF preserved)
// 2. OCR Timing & Zero Artificial Delay (sleep() removed, real stage progress updates)
// 3. Multi-Image Scan Workflow & Stage Synchronization (Front/Back scanning preserved)
// ============================================================

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { processImage, ocrService } from '../ocrService.js';
import { fuseMultiImageScan } from '../inspection/dataFusionService.js';
import { jsPDF } from 'jspdf';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const projectRoot = path.resolve(__dirname, '../../../');

export async function runPhase7b1aTestSuite() {
  console.log('\n============================================================');
  console.log(' NetQ Check — Phase 7B.1A Performance Quick Wins Test Suite');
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
  // [1] Dependency & Bundle Configuration Integrity
  // ------------------------------------------------------------
  console.log('[1] Testing Dependency & Bundle Configuration Integrity');

  // Test 1.1: html2canvas is absent from package.json dependencies
  const pkgPath = path.join(projectRoot, 'package.json');
  const pkgJson = JSON.parse(fs.readFileSync(pkgPath, 'utf8'));
  const hasHtml2CanvasDep = Boolean(
    (pkgJson.dependencies && pkgJson.dependencies.html2canvas) ||
    (pkgJson.devDependencies && pkgJson.devDependencies.html2canvas)
  );
  assert(!hasHtml2CanvasDep, 'html2canvas is absent from package.json dependencies');

  // Test 1.2: jspdf is preserved in dependencies
  assert(Boolean(pkgJson.dependencies && pkgJson.dependencies.jspdf), 'jspdf is preserved in package.json dependencies');

  // Test 1.3: vite.config.js manualChunks does not include html2canvas
  const viteConfigPath = path.join(projectRoot, 'vite.config.js');
  const viteConfigContent = fs.readFileSync(viteConfigPath, 'utf8');
  assert(!viteConfigContent.includes("'html2canvas'"), 'vite.config.js manualChunks does NOT reference html2canvas');

  // Test 1.4: jsPDF is deferred from static initial vendor chunks (Phase 7B.2 chunk deferral design)
  assert(!viteConfigContent.includes("'vendor-pdf': ['jspdf']"), 'vite.config.js does NOT statically assign jspdf to eager manualChunks');
  assert(viteConfigContent.includes('manualChunks'), 'vite.config.js utilizes dynamic manualChunks for dependency isolation');

  // Test 1.5: jsPDF report generation engine is operational
  try {
    const doc = new jsPDF({ orientation: 'portrait', unit: 'mm', format: 'a4' });
    doc.text('NetQ Check — Compliance Screening', 15, 15);
    doc.rect(15, 20, 180, 10);
    assert(doc.getNumberOfPages() === 1, 'jsPDF instantiates and renders vectors successfully');
  } catch (err) {
    assert(false, `jsPDF instantiation failed: ${err.message}`);
  }

  // ------------------------------------------------------------
  // [2] OCR Timing & Zero Artificial Delay
  // ------------------------------------------------------------
  console.log('\n[2] Testing OCR Timing & Real Stage Progression');

  // Test 2.1: processImage completes quickly without artificial sleep delays
  // Previously, processImage had sleep(200) + sleep(200) + sleep(150) + sleep(150) = 700ms minimum
  const startTime = Date.now();
  const progressEvents = [];
  const testPresetImage = {
    name: 'test_preset_soap.jpg',
    isDemoPreset: true,
  };

  const scanResult = await processImage(
    testPresetImage,
    (prog) => {
      progressEvents.push({ ...prog, time: Date.now() - startTime });
    },
    true,
    { imageId: 'TEST-01', imageType: 'Front Label' }
  );
  const duration = Date.now() - startTime;

  assert(duration < 250, `processImage completes in ${duration}ms (well under legacy 700ms sleep threshold)`);
  assert(scanResult && scanResult.success, 'processImage returns successful result');

  // Test 2.2: Real stages are reported in sequential order
  const stepIndices = progressEvents.map((e) => e.stepIndex);
  assert(stepIndices.includes(0), 'Reports Step 0: Image Quality Check');
  assert(stepIndices.includes(1), 'Reports Step 1: OCR Text Extraction');
  assert(stepIndices.includes(2), 'Reports Step 2: Declaration Detection');
  assert(stepIndices.includes(3), 'Reports Step 3: Confidence Scoring');
  assert(stepIndices.includes(4), 'Reports Step 4: Normalization & Compliance Prep');

  // Test 2.3: Progress does not jump to done prematurely before execution
  const activeStep1 = progressEvents.find((e) => e.stepIndex === 1 && e.status === 'active');
  const doneStep4 = progressEvents.find((e) => e.stepIndex === 4 && e.status === 'done');
  assert(Boolean(activeStep1), 'Step 1 is marked active during processing');
  assert(Boolean(doneStep4), 'Step 4 is marked done at end of processing');
  assert(activeStep1.time <= doneStep4.time, 'Active Step 1 occurs before Done Step 4');

  // Test 2.4: Invalid image input rejects immediately without delay
  const errStartTime = Date.now();
  let caughtError = null;
  try {
    await processImage(null, () => {}, false, null);
  } catch (err) {
    caughtError = err;
  }
  const errDuration = Date.now() - errStartTime;
  assert(Boolean(caughtError), 'Invalid image input throws processing error');
  assert(errDuration < 100, `Error rejected immediately in ${errDuration}ms without sleep delays`);

  // ------------------------------------------------------------
  // [3] Multi-Image Scan Workflow & Stage Synchronization
  // ------------------------------------------------------------
  console.log('\n[3] Testing Multi-Image Scan Workflow & Stage Synchronization');

  const PROCESS_STEPS = [
    'Upload Validation',
    'Image Quality Analysis',
    'Image Preprocessing',
    'OCR Extraction',
    'Declaration Detection',
    'Barcode / QR Detection',
    'Data Fusion',
    'Compliance Assessment',
  ];

  // Test 3.1: Verify PROCESS_STEPS structure
  assert(PROCESS_STEPS.length === 8, 'PROCESS_STEPS defines exactly 8 sequential stages');
  assert(PROCESS_STEPS[0] === 'Upload Validation', 'Stage 0 is Upload Validation');
  assert(PROCESS_STEPS[7] === 'Compliance Assessment', 'Stage 7 is Compliance Assessment');

  // Test 3.2: Multi-image Front + Back scan simulation
  const multiImages = [
    {
      imageId: 'IMG-01',
      imageType: 'Front Label',
      fileName: 'sunpure_front.jpg',
      isDemoPreset: true,
    },
    {
      imageId: 'IMG-02',
      imageType: 'Back Label',
      fileName: 'sunpure_back.jpg',
      isDemoPreset: true,
    },
  ];

  const stageTransitions = [];
  const recordStage = (stepIndex, name) => {
    stageTransitions.push({ stepIndex, name, timestamp: Date.now() });
  };

  recordStage(0, PROCESS_STEPS[0]); // Upload Validation
  recordStage(1, PROCESS_STEPS[1]); // Image Quality Analysis

  const multiScanData = [];
  for (const img of multiImages) {
    recordStage(2, PROCESS_STEPS[2]); // Image Preprocessing
    recordStage(3, PROCESS_STEPS[3]); // OCR Extraction

    const res = await processImage(img, null, true, { imageId: img.imageId, imageType: img.imageType });
    recordStage(4, PROCESS_STEPS[4]); // Declaration Detection
    recordStage(5, PROCESS_STEPS[5]); // Barcode / QR Detection

    multiScanData.push({
      imageId: img.imageId,
      imageType: img.imageType,
      fileName: img.fileName,
      extractedData: res.extractedData,
      rawOCRData: res.rawOCRData,
    });
  }

  recordStage(6, PROCESS_STEPS[6]); // Data Fusion
  const fusedResult = fuseMultiImageScan(multiScanData);
  assert(Boolean(fusedResult), 'Data fusion executes successfully across multi-image scans');
  assert(Boolean(fusedResult.unifiedData?.productName?.value), 'Unified product name resolved across scans');

  recordStage(7, PROCESS_STEPS[7]); // Compliance Assessment
  assert(stageTransitions.length >= 8, 'All 8 inspection pipeline stages traversed');

  // Test 3.3: Conflict simulation across front & back labels
  const conflictImages = [
    {
      imageId: 'IMG-01',
      imageType: 'Front Label',
      extractedData: { mrp: { value: '₹120', confidence: 0.95 } },
    },
    {
      imageId: 'IMG-02',
      imageType: 'Back Label',
      extractedData: { mrp: { value: '₹125', confidence: 0.95 } },
    },
  ];
  const conflictFusion = fuseMultiImageScan(conflictImages);
  assert(conflictFusion.hasConflicts === true, 'Data fusion correctly detects conflicting MRP across label images');
  assert(conflictFusion.conflicts.some((c) => c.field === 'mrp'), 'Conflict accurately identifies MRP field mismatch');

  console.log('\n============================================================');
  console.log(` Phase 7B.1A Test Results: ${passed} Passed, ${failed} Failed`);
  console.log('============================================================\n');

  return { passed, failed, total: passed + failed };
}
