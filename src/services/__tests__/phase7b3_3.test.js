// ============================================================
// NetQ Check — Phase 7B.3.3 Worker Lifecycle & Cancellation Suite
// Verifies safe singleton worker reset, idle cleanup, active-job
// tracking, cooperative AbortSignal cancellation, and race guards.
// ============================================================

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import {
  ocrService,
  processImage,
  getSharedOcrWorker,
  resetSharedOcrWorker,
  getOcrWorkerState,
  setOcrIdleTimeoutMs,
  setOcrWorkerFactory,
} from '../ocrService.js';
import { createOcrVariantSession } from '../imageProcessing/imagePreprocessor.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const projectRoot = path.resolve(__dirname, '../../../');

const FULL_LABEL = [
  'ABC Premium Basmati Rice',
  'Net Wt: 1 kg',
  'MRP: Rs. 120.00 (Incl. of all taxes)',
  'Mfd. by: ABC Foods Pvt. Ltd., Plot 14, Industrial Area, Bhopal, MP - 462001',
  'Mfg Date: 06/2026',
  'Best Before: 05/2028',
  'Consumer Care: 1800-123-4567 | care@abcfoods.com',
  'Country of Origin: India',
].join('\n');

function makeSimpleSession(imageFile) {
  return createOcrVariantSession(imageFile, {
    _loadImage: async () => ({ tag: 'MOCK_IMG' }),
    _renderBase: async () => ({
      width: 8,
      height: 8,
      originalDimensions: { width: 8, height: 8 },
      imageData: { width: 8, height: 8, data: new Uint8ClampedArray(8 * 8 * 4) },
    }),
    _toBlob: async () => 'data:image/png;base64,MOCK_VARIANT',
  });
}

export async function runPhase7B3_3Tests() {
  console.log('\n============================================================');
  console.log(' NetQ Check — Phase 7B.3.3 Worker Lifecycle & Cancellation');
  console.log('============================================================\n');

  let passed = 0;
  let failed = 0;

  async function asyncTest(name, fn) {
    try {
      await fn();
      console.log(`  ✓ PASS: ${name}`);
      passed++;
    } catch (err) {
      console.error(`  ✗ FAIL: ${name}`);
      console.error(`    ${err.message}`);
      failed++;
    } finally {
      setOcrWorkerFactory(null);
      setOcrIdleTimeoutMs(60000);
      await resetSharedOcrWorker();
    }
  }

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

  // ------------------------------------------------------------
  // [1] Worker Lifecycle Tests
  // ------------------------------------------------------------
  console.log('[1] Testing Worker Initialization, Reset & Idle Cleanup');

  await asyncTest('Concurrent initialization creates only one worker & sequential jobs reuse it', async () => {
    let createdCount = 0;
    setOcrWorkerFactory(async () => {
      createdCount++;
      await new Promise((r) => setTimeout(r, 15));
      return {
        id: createdCount,
        recognize: async () => ({ data: { text: FULL_LABEL, confidence: 92, lines: [] } }),
        terminate: async () => {},
      };
    });

    const [w1, w2] = await Promise.all([getSharedOcrWorker(), getSharedOcrWorker()]);
    assert.strictEqual(createdCount, 1, 'Concurrent callers coalesced to 1 worker');
    assert.strictEqual(w1, w2);

    const w3 = await getSharedOcrWorker();
    assert.strictEqual(w3, w1, 'Sequential call reuses existing worker');
    assert.strictEqual(createdCount, 1);
  });

  await asyncTest('Reset clears shared reference before terminate() completes; new caller never gets terminating worker', async () => {
    let createdCount = 0;
    let resolveTerminate;
    const terminateStarted = new Promise((res) => {
      setOcrWorkerFactory(async () => {
        createdCount++;
        const id = createdCount;
        return {
          id,
          recognize: async () => ({ data: { text: FULL_LABEL, confidence: 92, lines: [] } }),
          terminate: () => {
            if (id === 1) {
              return new Promise((r) => {
                resolveTerminate = r;
                res();
              });
            }
            return Promise.resolve();
          },
        };
      });
    });

    const w1 = await getSharedOcrWorker();
    assert.strictEqual(w1.id, 1);

    const resetPromise = resetSharedOcrWorker();
    await terminateStarted;

    // Immediately after reset starts (before terminate() resolves), shared state must already be cleared
    assert.strictEqual(getOcrWorkerState().hasWorker, false, 'Shared reference cleared before terminate resolves');

    const w2 = await getSharedOcrWorker();
    assert.strictEqual(w2.id, 2, 'New caller received fresh replacement worker, never terminating worker');

    resolveTerminate();
    await resetPromise;

    // Old reset finishing must NOT clear replacement worker w2
    assert.strictEqual(getOcrWorkerState().hasWorker, true);
    assert.strictEqual(await getSharedOcrWorker(), w2);
  });

  await asyncTest('Idle worker terminates after configured timeout', async () => {
    let terminatedCount = 0;
    setOcrIdleTimeoutMs(25);
    setOcrWorkerFactory(async () => ({
      recognize: async () => ({ data: { text: FULL_LABEL, confidence: 92, lines: [] } }),
      terminate: async () => {
        terminatedCount++;
      },
    }));

    await ocrService.extractText('data:image/png;base64,TEST', false, {
      _forceLoadable: true,
      _createSession: makeSimpleSession,
    });

    assert.strictEqual(getOcrWorkerState().activeOcrJobs, 0);
    assert.strictEqual(getOcrWorkerState().hasWorker, true);

    await new Promise((r) => setTimeout(r, 60));
    assert.strictEqual(terminatedCount, 1, 'Idle worker terminated after timeout');
    assert.strictEqual(getOcrWorkerState().hasWorker, false);
  });

  await asyncTest('Active jobs prevent idle termination & replacement worker is unaffected by old timer', async () => {
    let terminatedWorkers = [];
    let created = 0;
    let releaseSlowRecognize;

    setOcrIdleTimeoutMs(25);
    setOcrWorkerFactory(async () => {
      const id = ++created;
      return {
        id,
        recognize: () =>
          new Promise((resolve) => {
            releaseSlowRecognize = () => resolve({ data: { text: FULL_LABEL, confidence: 92, lines: [] } });
          }),
        terminate: async () => {
          terminatedWorkers.push(id);
        },
      };
    });

    const job1 = ocrService.extractText('data:image/png;base64,TEST', false, {
      _forceLoadable: true,
      _createSession: makeSimpleSession,
    });

    await new Promise((r) => setTimeout(r, 45));
    assert.strictEqual(getOcrWorkerState().activeOcrJobs, 1);
    assert.strictEqual(terminatedWorkers.length, 0, 'Active job prevents idle termination');

    releaseSlowRecognize();
    await job1;
    assert.strictEqual(getOcrWorkerState().activeOcrJobs, 0);
    assert.strictEqual(getOcrWorkerState().hasIdleTimer, true);

    // Manually reset and start a fresh worker before old timer fires
    await resetSharedOcrWorker();
    const w2 = await getSharedOcrWorker();
    assert.strictEqual(w2.id, 2);

    await new Promise((r) => setTimeout(r, 45));
    assert.deepStrictEqual(terminatedWorkers, [1], 'Old timer/reset never terminates replacement worker 2');
    assert.strictEqual(getOcrWorkerState().hasWorker, true);
  });

  await asyncTest('Genuine recognition error resets broken worker and recovers on next scan', async () => {
    let created = 0;
    let terminated = 0;

    setOcrWorkerFactory(async () => {
      const id = ++created;
      return {
        id,
        recognize: async () => {
          if (id === 1) throw new Error('WASM memory out of bounds');
          return { data: { text: FULL_LABEL, confidence: 92, lines: [] } };
        },
        terminate: async () => {
          terminated++;
        },
      };
    });

    const res1 = await ocrService.extractText('data:image/png;base64,TEST1', false, {
      _forceLoadable: true,
      _createSession: makeSimpleSession,
    });
    assert.strictEqual(res1.rawText, '');
    assert.strictEqual(terminated, 1, 'Broken worker terminated');
    assert.strictEqual(getOcrWorkerState().hasWorker, false);

    const res2 = await ocrService.extractText('data:image/png;base64,TEST2', false, {
      _forceLoadable: true,
      _createSession: makeSimpleSession,
    });
    assert.strictEqual(created, 2, 'Fresh worker created after recovery');
    assert.strictEqual(res2.extractedData.mrp.value, '₹120.00');
  });

  // ------------------------------------------------------------
  // [2] Cooperative AbortSignal Cancellation Tests
  // ------------------------------------------------------------
  console.log('\n[2] Testing Cooperative AbortSignal Cancellation');

  await asyncTest('Already-aborted signal prevents worker acquisition and throws AbortError', async () => {
    let factoryCalls = 0;
    setOcrWorkerFactory(async () => {
      factoryCalls++;
      return { recognize: async () => ({ data: { text: '', confidence: 0, lines: [] } }), terminate: async () => {} };
    });

    const controller = new AbortController();
    controller.abort();

    let caught = null;
    try {
      await processImage('data:image/png;base64,TEST', () => {}, false, {
        _forceLoadable: true,
        signal: controller.signal,
      });
    } catch (err) {
      caught = err;
    }

    assert.ok(caught && caught.name === 'AbortError', 'Throws AbortError');
    assert.strictEqual(factoryCalls, 0, 'Worker was never initialized');
    assert.strictEqual(getOcrWorkerState().activeOcrJobs, 0);
  });

  await asyncTest('Cancellation between OCR passes skips remaining passes, disposes session, and keeps worker healthy', async () => {
    let terminated = 0;
    let recognizeCalls = 0;
    let sessionRef = null;
    const controller = new AbortController();

    setOcrWorkerFactory(async () => ({
      recognize: async () => {
        recognizeCalls++;
        // Abort right after 1st pass (0 deg garbled) so rotation passes [90, 270, 180] are skipped
        controller.abort();
        return { data: { text: 'qx', confidence: 15, lines: [] } };
      },
      terminate: async () => {
        terminated++;
      },
    }));

    let caught = null;
    try {
      await ocrService.extractText('data:image/png;base64,TEST', false, {
        _forceLoadable: true,
        signal: controller.signal,
        _createSession: (img) => {
          sessionRef = makeSimpleSession(img);
          return sessionRef;
        },
      });
    } catch (err) {
      caught = err;
    }

    assert.ok(caught && caught.name === 'AbortError', 'Throws AbortError');
    assert.strictEqual(recognizeCalls, 1, 'Remaining rotation and contrast passes skipped');
    assert.strictEqual(terminated, 0, 'AbortError does NOT terminate healthy shared worker');
    assert.strictEqual(getOcrWorkerState().hasWorker, true);
    assert.strictEqual(getOcrWorkerState().activeOcrJobs, 0, 'Active-job count returned to 0');
    assert.strictEqual(sessionRef.getStats().disposed, true, 'Variant session disposed on cancellation');
  });

  await asyncTest('Cancellation during active recognition discards late result and allows Scan B on same healthy worker', async () => {
    let created = 0;
    let releaseScanA;
    const controllerA = new AbortController();
    const controllerB = new AbortController();

    setOcrWorkerFactory(async () => {
      created++;
      let call = 0;
      return {
        recognize: () => {
          call++;
          if (call === 1) {
            return new Promise((resolve) => {
              releaseScanA = () => resolve({ data: { text: FULL_LABEL, confidence: 90, lines: [] } });
            });
          }
          return Promise.resolve({ data: { text: FULL_LABEL.replace('120.00', '250.00'), confidence: 94, lines: [] } });
        },
        terminate: async () => {},
      };
    });

    const scanAPromise = ocrService.extractText('data:image/png;base64,SCAN_A', false, {
      _forceLoadable: true,
      signal: controllerA.signal,
      _createSession: makeSimpleSession,
    });

    // Wait one tick so Scan A is inside worker.recognize()
    await new Promise((r) => setTimeout(r, 10));
    controllerA.abort();
    releaseScanA();

    let errA = null;
    try {
      await scanAPromise;
    } catch (err) {
      errA = err;
    }
    assert.ok(errA && errA.name === 'AbortError', 'Scan A late result discarded with AbortError');

    const resB = await ocrService.extractText('data:image/png;base64,SCAN_B', false, {
      _forceLoadable: true,
      signal: controllerB.signal,
      _createSession: makeSimpleSession,
    });
    assert.strictEqual(created, 1, 'Scan B reused the same healthy worker');
    assert.strictEqual(resB.extractedData.mrp.value, '₹250.00');
  });

  await asyncTest('Test A: Queued job reacquires fresh replacement worker after Job 1 fails and terminates worker1', async () => {
    let created = 0;
    const recognizeCallsByWorker = { 1: 0, 2: 0 };
    const terminatedWorkers = [];
    let failJob1;
    let job1EnteredRecognizeResolve;
    const job1EnteredRecognize = new Promise((r) => {
      job1EnteredRecognizeResolve = r;
    });

    setOcrWorkerFactory(async () => {
      const id = ++created;
      return {
        id,
        recognize: () => {
          recognizeCallsByWorker[id] = (recognizeCallsByWorker[id] || 0) + 1;
          if (id === 1 && recognizeCallsByWorker[1] === 1) {
            job1EnteredRecognizeResolve();
            return new Promise((_resolve, reject) => {
              failJob1 = () => reject(new Error('Simulated worker1 crash'));
            });
          }
          if (id === 1) {
            throw new Error('BUG: Job 2 called recognize() on terminated worker1!');
          }
          return Promise.resolve({ data: { text: FULL_LABEL.replace('120.00', '399.00'), confidence: 95, lines: [] } });
        },
        terminate: async () => {
          terminatedWorkers.push(id);
        },
      };
    });

    const job1Promise = ocrService.extractText('data:image/png;base64,JOB1', false, {
      _forceLoadable: true,
      _createSession: makeSimpleSession,
    });

    await job1EnteredRecognize;

    // Start Job 2 while Job 1 is still active inside worker1.recognize()
    const job2Promise = ocrService.extractText('data:image/png;base64,JOB2', false, {
      _forceLoadable: true,
      _createSession: makeSimpleSession,
    });

    // Give Job 2 a tick to enqueue onto recognizeChain, then fail Job 1
    await new Promise((r) => setTimeout(r, 10));
    failJob1();

    const [res1, res2] = await Promise.all([job1Promise, job2Promise]);
    assert.strictEqual(res1.rawText, '', 'Job 1 fell back gracefully after worker1 crash');
    assert.deepStrictEqual(terminatedWorkers, [1], 'worker1 was terminated');
    assert.strictEqual(recognizeCallsByWorker[1], 1, 'Job 2 never called worker1.recognize() after termination');
    assert.strictEqual(recognizeCallsByWorker[2], 1, 'Job 2 reacquired replacement worker2');
    assert.strictEqual(res2.extractedData.mrp.value, '₹399.00', 'Job 2 succeeded on worker2');
    assert.strictEqual(getOcrWorkerState().activeOcrJobs, 0);
  });

  await asyncTest('Test B: Queued job cancelled before its turn throws AbortError without calling worker.recognize()', async () => {
    let recognizeCalls = 0;
    let terminated = 0;
    let releaseJob1;
    let job1EnteredResolve;
    const job1Entered = new Promise((r) => {
      job1EnteredResolve = r;
    });

    setOcrWorkerFactory(async () => ({
      recognize: () => {
        recognizeCalls++;
        if (recognizeCalls === 1) {
          job1EnteredResolve();
          return new Promise((resolve) => {
            releaseJob1 = () => resolve({ data: { text: FULL_LABEL, confidence: 92, lines: [] } });
          });
        }
        return Promise.resolve({ data: { text: FULL_LABEL.replace('120.00', '500.00'), confidence: 94, lines: [] } });
      },
      terminate: async () => {
        terminated++;
      },
    }));

    const controller2 = new AbortController();

    const job1Promise = ocrService.extractText('data:image/png;base64,JOB1', false, {
      _forceLoadable: true,
      _createSession: makeSimpleSession,
    });

    await job1Entered;

    const job2Promise = ocrService.extractText('data:image/png;base64,JOB2', false, {
      _forceLoadable: true,
      signal: controller2.signal,
      _createSession: makeSimpleSession,
    });

    // Abort Job 2 while it is waiting in recognizeChain behind Job 1
    await new Promise((r) => setTimeout(r, 10));
    controller2.abort();

    // Now allow Job 1 to finish
    releaseJob1();

    const res1 = await job1Promise;
    assert.strictEqual(res1.extractedData.mrp.value, '₹120.00');

    let job2Err = null;
    try {
      await job2Promise;
    } catch (err) {
      job2Err = err;
    }

    assert.ok(job2Err && job2Err.name === 'AbortError', 'Job 2 rejected with AbortError');
    assert.strictEqual(recognizeCalls, 1, 'Job 2 never called worker.recognize()');
    assert.strictEqual(terminated, 0, 'Healthy worker was NOT terminated by Job 2 cancellation');

    // Verify queue remains usable for a subsequent Job 3
    const res3 = await ocrService.extractText('data:image/png;base64,JOB3', false, {
      _forceLoadable: true,
      _createSession: makeSimpleSession,
    });
    assert.strictEqual(recognizeCalls, 2, 'Job 3 used the healthy queue and worker');
    assert.strictEqual(res3.extractedData.mrp.value, '₹500.00');
    assert.strictEqual(getOcrWorkerState().activeOcrJobs, 0);
  });

  // ------------------------------------------------------------
  // [3] ScanProduct & useOCR Race Guard Verification
  // ------------------------------------------------------------
  console.log('\n[3] Testing ScanProduct & useOCR Race Guards and Backwards Compatibility');

  test('ScanProduct.jsx implements activeScanIdRef, activeAbortRef, isMountedRef, and cancelActiveScan guards', () => {
    const src = fs.readFileSync(path.join(projectRoot, 'src/pages/ScanProduct.jsx'), 'utf8');
    assert(src.includes('activeScanIdRef'), 'ScanProduct defines activeScanIdRef');
    assert(src.includes('activeAbortRef'), 'ScanProduct defines activeAbortRef');
    assert(src.includes('isMountedRef'), 'ScanProduct defines isMountedRef');
    assert(src.includes('cancelActiveScan'), 'ScanProduct calls cancelActiveScan on clear, unmount, and new scan');
    assert(src.includes('isScanCurrent()'), 'ScanProduct guards post-await state updates with isScanCurrent()');
    assert(src.includes('activeScanIdRef.current === scanId'), 'ScanProduct guards setIsAnalyzing(false) against stale scans');
  });

  test('useOCR.js implements activeRequestIdRef and silent AbortError handling', () => {
    const src = fs.readFileSync(path.join(projectRoot, 'src/hooks/useOCR.js'), 'utf8');
    assert(src.includes('activeRequestIdRef'), 'useOCR tracks activeRequestIdRef');
    assert(src.includes("err?.name === 'AbortError'"), 'useOCR handles AbortError without showing error banner');
    assert(src.includes('activeRequestIdRef.current === requestId'), 'useOCR prevents stale resolution from clearing processing flag');
  });

  await asyncTest('Calls without AbortSignal continue working seamlessly across sequential images', async () => {
    setOcrWorkerFactory(async () => ({
      recognize: async () => ({ data: { text: FULL_LABEL, confidence: 92, lines: [] } }),
      terminate: async () => {},
    }));

    const r1 = await processImage('data:image/png;base64,IMG1', () => {}, false, {
      _forceLoadable: true,
      _createSession: makeSimpleSession,
    });
    const r2 = await processImage('data:image/png;base64,IMG2', () => {}, false, {
      _forceLoadable: true,
      _createSession: makeSimpleSession,
    });

    assert.strictEqual(r1.extractedData.mrp.value, '₹120.00');
    assert.strictEqual(r2.extractedData.mrp.value, '₹120.00');
    assert.strictEqual(getOcrWorkerState().activeOcrJobs, 0);
  });

  // ------------------------------------------------------------
  // Summary
  // ------------------------------------------------------------
  console.log('\n============================================================');
  console.log(` Phase 7B.3.3 Test Results: ${passed} Passed, ${failed} Failed`);
  console.log('============================================================\n');

  if (failed > 0) {
    throw new Error(`Phase 7B.3.3 test suite failed with ${failed} failure(s)`);
  }

  return { passed, failed };
}

if (process.argv[1] && process.argv[1].endsWith('phase7b3_3.test.js')) {
  runPhase7B3_3Tests().catch((err) => {
    console.error(err);
    process.exit(1);
  });
}
