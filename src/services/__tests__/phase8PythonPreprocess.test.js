// ============================================================
// NetQ Check — Phase 8: Python + OpenCV Preprocessing Integration Tests
// ============================================================

import {
  checkPythonBackendHealth,
  preprocessWithPythonBackend,
  PythonBackendError,
} from '../imageProcessing/pythonPreprocessService.js';

export async function runPhase8PythonPreprocessTests() {
  let passed = 0;
  let failed = 0;

  async function test(name, fn) {
    try {
      await fn();
      console.log(`  ✓ PASS: ${name}`);
      passed++;
    } catch (err) {
      console.error(`  ✕ FAIL: ${name}\n    ${err.message}`);
      failed++;
    }
  }

  function assert(cond, msg) {
    if (!cond) throw new Error(msg || 'Assertion failed');
  }

  console.log('\n--- Running Phase 8 Python + OpenCV Integration Tests ---');

  const originalFetch = globalThis.fetch;

  try {
    await test('1. checkPythonBackendHealth returns parsed JSON when backend is healthy', async () => {
      globalThis.fetch = async (url) => {
        assert(url.endsWith('/health'), 'Calls /health endpoint');
        return {
          ok: true,
          status: 200,
          json: async () => ({ status: 'ok', opencvVersion: '5.1.0', pythonVersion: '3.15.2' }),
        };
      };
      const health = await checkPythonBackendHealth({ baseUrl: 'http://127.0.0.1:5001' });
      assert(health.status === 'ok', 'Status is ok');
      assert(health.opencvVersion === '5.1.0', 'OpenCV version parsed');
    });

    await test('2. checkPythonBackendHealth throws PythonBackendError when backend is unreachable', async () => {
      globalThis.fetch = async () => {
        throw new TypeError('fetch failed');
      };
      let caught = null;
      try {
        await checkPythonBackendHealth({ baseUrl: 'http://127.0.0.1:5001' });
      } catch (err) {
        caught = err;
      }
      assert(caught instanceof PythonBackendError, 'Throws PythonBackendError');
      assert(caught.code === 'PYTHON_BACKEND_UNAVAILABLE', 'Sets PYTHON_BACKEND_UNAVAILABLE code');
    });

    await test('3. preprocessWithPythonBackend sends image copy and parses OpenCV headers', async () => {
      const sampleInput = new File([new Uint8Array([137, 80, 78, 71])], 'jeera_label.webp', {
        type: 'image/webp',
      });
      let capturedMethod = '';
      let capturedHasFile = false;
      globalThis.fetch = async (url, init) => {
        assert(url.endsWith('/preprocess'), 'Calls /preprocess endpoint');
        capturedMethod = init.method;
        capturedHasFile = init.body instanceof FormData && init.body.get('image') !== null;
        return {
          ok: true,
          status: 200,
          blob: async () => new Blob([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])], { type: 'image/png' }),
          headers: new Headers({
            'X-OpenCV-Version': '5.1.0',
            'X-Original-Width': '960',
            'X-Original-Height': '1280',
            'X-Preprocess-Width': '960',
            'X-Preprocess-Height': '1280',
            'X-Preprocess-Resized': 'false',
            'X-Preprocess-Resize-Mode': 'none',
            'X-Preprocess-Threshold-Applied': 'false',
            'X-Preprocess-Pipeline': 'grayscale,bilateral_denoise,clahe_contrast',
            'X-Preprocess-Time-Ms': '24.5',
          }),
        };
      };

      const res = await preprocessWithPythonBackend(sampleInput, { baseUrl: 'http://127.0.0.1:5001' });
      assert(capturedMethod === 'POST', 'Uses POST method');
      assert(capturedHasFile, 'Uploads image in FormData');
      assert(res.processedFile instanceof File, 'Returns File object');
      assert(res.processedFile.name === 'opencv_jeera_label.png', 'Renames to opencv_*.png');
      assert(res.metadata.engine === 'python-opencv', 'Sets python-opencv engine');
      assert(res.metadata.opencvVersion === '5.1.0', 'Captures OpenCV version');
      assert(res.metadata.pipeline.length === 3, 'Parses pipeline steps');
    });

    await test('4. preprocessWithPythonBackend surfaces backend 400 error explicitly', async () => {
      const badInput = new File([new Uint8Array([1, 2, 3])], 'corrupt.png', { type: 'image/png' });
      globalThis.fetch = async () => ({
        ok: false,
        status: 400,
        json: async () => ({ error: 'Unable to decode image.', code: 'INVALID_IMAGE' }),
      });

      let caught = null;
      try {
        await preprocessWithPythonBackend(badInput, { baseUrl: 'http://127.0.0.1:5001' });
      } catch (err) {
        caught = err;
      }
      assert(caught instanceof PythonBackendError, 'Throws PythonBackendError');
      assert(caught.code === 'INVALID_IMAGE', 'Preserves backend error code');
      assert(caught.message.includes('Unable to decode image'), 'Includes backend error message');
    });

    await test('5. preprocessWithPythonBackend preserves AbortError when scan is cancelled', async () => {
      const sampleInput = new File([new Uint8Array([1, 2, 3])], 'label.png', { type: 'image/png' });
      const controller = new AbortController();
      controller.abort();
      globalThis.fetch = async (_url, init) => {
        if (init?.signal?.aborted) {
          const abortErr = new Error('Aborted');
          abortErr.name = 'AbortError';
          throw abortErr;
        }
        throw new Error('Should have aborted');
      };

      let caught = null;
      try {
        await preprocessWithPythonBackend(sampleInput, {
          baseUrl: 'http://127.0.0.1:5001',
          signal: controller.signal,
        });
      } catch (err) {
        caught = err;
      }
      assert(caught?.name === 'AbortError', 'Propagates AbortError cleanly');
    });
  } finally {
    globalThis.fetch = originalFetch;
  }

  console.log(`Phase 8 Python + OpenCV Results: ${passed}/${passed + failed} Passed`);
  return { passed, failed };
}
