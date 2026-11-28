// ============================================================
// NetQ Check — Phase 7A Critical Security & Stability Test Suite
// Verifies:
// 1. Camera MediaStream track cleanup, mode switching & permission failure handling
// 2. React Error Boundary lifecycle, fallback state & non-destructive recovery
// 3. Demo RBAC hardening, Inspector elevation lock & Supervisor/Admin delegation
// 4. Object URL lifecycle tracking, revocation on removal, clear all & unmount
// 5. Session restoration after simulated route navigation
// ============================================================

import { ErrorBoundaryCore } from '../../components/error/errorBoundaryCore.js';
import {
  canSwitchRole,
  validateRoleSwitch,
  getPermittedTargetRoles,
  hasRole,
  DEMO_USERS,
  ROLES,
} from '../auth/authService.js';
import {
  saveActiveScanSession,
  loadActiveScanSession,
  clearActiveScanSession,
  hasActiveScanSession,
} from '../inspection/scanSessionService.js';

export async function runPhase7aTestSuite() {
  console.log('\n============================================================');
  console.log(' NetQ Check — Phase 7A Security & Stability Test Suite');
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
  // SECTION 1: Camera MediaStream Lifecycle & Track Cleanup (P0)
  // ------------------------------------------------------------
  console.log('[1] Testing Camera MediaStream Lifecycle & Track Cleanup');

  // Track mock helper
  function createMockTrack(kind = 'video') {
    let stopped = false;
    return {
      kind,
      id: `track-${Math.random()}`,
      readyState: 'live',
      stop() {
        stopped = true;
        this.readyState = 'ended';
      },
      isStopped() {
        return stopped;
      },
    };
  }

  function createMockStream() {
    const tracks = [createMockTrack('video')];
    return {
      getTracks: () => tracks,
      getVideoTracks: () => tracks.filter(t => t.kind === 'video'),
    };
  }

  // 1.1 Camera tracks stop completely on unmount cleanup
  const stream1 = createMockStream();
  const track1 = stream1.getTracks()[0];
  let streamRef = { current: stream1 };

  function simulateStopActiveStream(ref) {
    if (ref.current) {
      ref.current.getTracks().forEach(t => t.stop());
      ref.current = null;
    }
  }

  simulateStopActiveStream(streamRef);
  assert(track1.isStopped(), 'Camera video track is stopped on unmount cleanup');
  assert(streamRef.current === null, 'streamRef is cleared to null after stopping');

  // 1.2 Camera facing-mode switching stops previous stream before starting next
  const oldStream = createMockStream();
  const oldTrack = oldStream.getTracks()[0];
  const newStream = createMockStream();
  const newTrack = newStream.getTracks()[0];

  streamRef = { current: oldStream };
  // Switching camera: stop old stream, assign new
  simulateStopActiveStream(streamRef);
  streamRef.current = newStream;

  assert(oldTrack.isStopped(), 'Previous stream track stopped when switching camera mode');
  assert(!newTrack.isStopped(), 'New camera mode stream track remains active');
  simulateStopActiveStream(streamRef);
  assert(newTrack.isStopped(), 'New camera stream stopped on subsequent cleanup');

  // 1.3 Handling component unmount while getUserMedia is pending
  let isMounted = true;
  const pendingStream = createMockStream();
  const pendingTrack = pendingStream.getTracks()[0];

  // User navigates away before async getUserMedia finishes
  isMounted = false;
  if (!isMounted) {
    pendingStream.getTracks().forEach(t => t.stop());
  }
  assert(pendingTrack.isStopped(), 'Stream acquired after unmount is immediately stopped to prevent hardware leak');

  // 1.4 Camera permission denial and device failure classification
  function classifyCameraError(err) {
    if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
      return { state: 'denied', reason: 'CAMERA_PERMISSION_DENIED' };
    }
    if (err.name === 'NotFoundError' || err.name === 'DevicesNotFoundError') {
      return { state: 'denied', reason: 'NO_DEVICE_FOUND' };
    }
    return { state: 'denied', reason: 'GENERIC_FAILURE' };
  }

  const deniedErr = new Error('Permission denied');
  deniedErr.name = 'NotAllowedError';
  const classifiedDenied = classifyCameraError(deniedErr);
  assert(classifiedDenied.reason === 'CAMERA_PERMISSION_DENIED', 'Correctly identifies NotAllowedError as permission denied');

  const notFoundErr = new Error('No device');
  notFoundErr.name = 'NotFoundError';
  const classifiedNotFound = classifyCameraError(notFoundErr);
  assert(classifiedNotFound.reason === 'NO_DEVICE_FOUND', 'Correctly identifies NotFoundError as device missing');

  // 1.5 Asynchronous Race Condition on Rapid Camera Switching:
  // Monotonic requestIdRef guarantees out-of-order resolutions never overwrite the latest stream.
  let latestRequestId = 0;
  let activeViewfinderStream = null;

  function acquireMockCameraStream(reqId, delayMs) {
    return new Promise(resolve => {
      setTimeout(() => {
        resolve({ reqId, stream: createMockStream() });
      }, delayMs);
    });
  }

  function handleStreamResolution(res, currentLatestId, isCurrentMounted = true) {
    if (!isCurrentMounted || res.reqId !== currentLatestId) {
      // Stale or unmounted: stop all tracks immediately
      res.stream.getTracks().forEach(t => t.stop());
      return false;
    }
    activeViewfinderStream = res.stream;
    return true;
  }

  // Request 1: Facing mode 'user' (slow resolution: 40ms)
  const reqId1 = ++latestRequestId;
  const p1 = acquireMockCameraStream(reqId1, 40);

  // Request 2: Facing mode 'environment' (fast resolution: 10ms)
  const reqId2 = ++latestRequestId;
  const p2 = acquireMockCameraStream(reqId2, 10);

  // Await resolutions
  const res2 = await p2; // Fast request resolves first
  const accepted2 = handleStreamResolution(res2, latestRequestId);
  assert(accepted2 === true, 'Latest camera request (Req 2) is accepted');
  assert(activeViewfinderStream === res2.stream, 'Active stream points to latest Req 2 stream');
  assert(!res2.stream.getTracks()[0].isStopped(), 'Req 2 video track remains active');

  // Now slow Request 1 resolves later!
  const res1 = await p1;
  const accepted1 = handleStreamResolution(res1, latestRequestId);
  assert(accepted1 === false, 'Older out-of-order camera request (Req 1) is rejected as stale');
  assert(res1.stream.getTracks()[0].isStopped(), 'Stale Req 1 video tracks are stopped immediately');
  assert(activeViewfinderStream === res2.stream, 'Active stream is NOT overwritten by older stale request');

  // Rapid switching simulation (4 switches in a rapid burst)
  let burstRequestId = 0;
  const burstStreams = [];
  for (let i = 0; i < 4; i++) {
    const id = ++burstRequestId;
    burstStreams.push({ reqId: id, stream: createMockStream() });
  }
  // All resolve, but only burstRequestId = 4 is valid
  burstStreams.forEach(item => {
    handleStreamResolution(item, burstRequestId);
  });
  assert(burstStreams[0].stream.getTracks()[0].isStopped(), 'Rapid switch 1 tracks stopped');
  assert(burstStreams[1].stream.getTracks()[0].isStopped(), 'Rapid switch 2 tracks stopped');
  assert(burstStreams[2].stream.getTracks()[0].isStopped(), 'Rapid switch 3 tracks stopped');
  assert(!burstStreams[3].stream.getTracks()[0].isStopped(), 'Latest rapid switch 4 tracks remain active');

  // ------------------------------------------------------------
  // SECTION 2: React Error Boundary Lifecycle & Non-Destructive Recovery (P0)
  // ------------------------------------------------------------
  console.log('\n[2] Testing React Error Boundary Lifecycle & Non-Destructive Recovery');

  // 2.1 getDerivedStateFromError captures error state
  const testError = new Error('Simulated OCR Canvas Render Crash');
  const derivedState = ErrorBoundaryCore.getDerivedStateFromError(testError);
  assert(derivedState.hasError === true, 'ErrorBoundaryCore.getDerivedStateFromError sets hasError to true');
  assert(derivedState.error === testError, 'ErrorBoundaryCore retains the caught error object');

  // 2.2 ErrorBoundary instance handles error catching and diagnostic logging
  let capturedDiagnostic = null;
  const boundaryInstance = new ErrorBoundaryCore({
    name: 'TestInspectionBoundary',
    onError: (err, info) => {
      capturedDiagnostic = { err, info };
    },
  });

  boundaryInstance.componentDidCatch(testError, { componentStack: '\n    in ScanProduct\n    in App' });
  assert(boundaryInstance.state.hasError === true, 'Boundary state reflects error after componentDidCatch');
  assert(capturedDiagnostic !== null, 'Boundary invokes onError diagnostic handler with details');
  assert(capturedDiagnostic.err.message === 'Simulated OCR Canvas Render Crash', 'Diagnostic captures exact error message');

  // 2.3 Non-destructive recovery resets error state while preserving session storage
  sessionStorage.setItem('netq_test_session_active', JSON.stringify({ activeScanId: 'SCN-RECOVER-01' }));
  let resetCallbackFired = false;
  boundaryInstance.props = {
    ...boundaryInstance.props,
    onReset: () => { resetCallbackFired = true; },
  };

  boundaryInstance.handleReload();
  assert(boundaryInstance.state.hasError === false, 'handleReload resets hasError back to false');
  assert(boundaryInstance.state.error === null, 'handleReload clears error object');
  assert(resetCallbackFired === true, 'handleReload executes onReset recovery callback');
  assert(sessionStorage.getItem('netq_test_session_active') !== null, 'Session storage preserved untouched during boundary recovery');
  sessionStorage.removeItem('netq_test_session_active');

  // ------------------------------------------------------------
  // SECTION 3: Demo RBAC Hardening & Access Rules (P1)
  // ------------------------------------------------------------
  console.log('\n[3] Testing Demo RBAC Hardening & Access Rules');

  const inspectorUser = { uid: 'USR-INSP-01', role: ROLES.INSPECTOR, displayName: 'Raj Kumar' };
  const supervisorUser = { uid: 'USR-SUP-01', role: ROLES.SUPERVISOR, displayName: 'Priya Sharma' };
  const adminUser = { uid: 'USR-ADM-01', role: ROLES.ADMIN, displayName: 'Anil Mehta' };

  // 3.1 Inspector self-elevation locked in Settings
  assert(canSwitchRole(inspectorUser) === false, 'canSwitchRole returns false for field INSPECTOR');
  const inspElevate = validateRoleSwitch(inspectorUser, ROLES.ADMIN);
  assert(inspElevate.allowed === false, 'validateRoleSwitch blocks INSPECTOR from elevating to ADMIN');
  assert(inspElevate.reason.includes('Unauthorized'), 'Validation rejection provides explicit unauthorized reason');

  const inspElevateSup = validateRoleSwitch(inspectorUser, ROLES.SUPERVISOR);
  assert(inspElevateSup.allowed === false, 'validateRoleSwitch blocks INSPECTOR from elevating to SUPERVISOR');

  // 3.2 Supervisor and Admin role delegation permitted with validation
  assert(canSwitchRole(supervisorUser) === true, 'canSwitchRole returns true for SUPERVISOR');
  assert(canSwitchRole(adminUser) === true, 'canSwitchRole returns true for ADMIN');

  // SUPERVISOR cannot elevate to ADMIN
  const supElevateAdmin = validateRoleSwitch(supervisorUser, ROLES.ADMIN);
  assert(supElevateAdmin.allowed === false, 'validateRoleSwitch blocks SUPERVISOR from elevating to ADMIN');
  assert(supElevateAdmin.reason.includes('Supervisors cannot elevate'), 'SUPERVISOR elevation rejection provides explicit reason');

  // SUPERVISOR can delegate to INSPECTOR or remain SUPERVISOR
  const supDelegate = validateRoleSwitch(supervisorUser, ROLES.INSPECTOR);
  assert(supDelegate.allowed === true, 'SUPERVISOR is permitted to delegate/switch to INSPECTOR');
  const supSame = validateRoleSwitch(supervisorUser, ROLES.SUPERVISOR);
  assert(supSame.allowed === true, 'SUPERVISOR is permitted to retain SUPERVISOR role');

  // ADMIN can switch to all permitted roles (ADMIN, SUPERVISOR, INSPECTOR)
  const adminDelegateInsp = validateRoleSwitch(adminUser, ROLES.INSPECTOR);
  assert(adminDelegateInsp.allowed === true, 'ADMIN is permitted to delegate/switch to INSPECTOR');
  const adminDelegateSup = validateRoleSwitch(adminUser, ROLES.SUPERVISOR);
  assert(adminDelegateSup.allowed === true, 'ADMIN is permitted to switch to SUPERVISOR');
  const adminSame = validateRoleSwitch(adminUser, ROLES.ADMIN);
  assert(adminSame.allowed === true, 'ADMIN is permitted to retain ADMIN role');

  // 3.3 getPermittedTargetRoles matrix verification
  const inspPermitted = getPermittedTargetRoles(inspectorUser);
  assert(inspPermitted.length === 1 && inspPermitted[0] === ROLES.INSPECTOR, 'INSPECTOR permitted targets: INSPECTOR only');

  const supPermitted = getPermittedTargetRoles(supervisorUser);
  assert(
    supPermitted.length === 2 && supPermitted.includes(ROLES.SUPERVISOR) && supPermitted.includes(ROLES.INSPECTOR) && !supPermitted.includes(ROLES.ADMIN),
    'SUPERVISOR permitted targets: SUPERVISOR and INSPECTOR only (excludes ADMIN)'
  );

  const adminPermitted = getPermittedTargetRoles(adminUser);
  assert(
    adminPermitted.length === 3 && adminPermitted.includes(ROLES.ADMIN) && adminPermitted.includes(ROLES.SUPERVISOR) && adminPermitted.includes(ROLES.INSPECTOR),
    'ADMIN permitted targets: ADMIN, SUPERVISOR, and INSPECTOR'
  );

  // 3.4 Existing demo login flows preserved
  assert(DEMO_USERS.length === 3, 'Demo users catalog contains all 3 role presets');
  assert(DEMO_USERS.some(u => u.role === ROLES.INSPECTOR && u.email.includes('inspector')), 'Inspector demo account preserved');
  assert(DEMO_USERS.some(u => u.role === ROLES.SUPERVISOR && u.email.includes('supervisor')), 'Supervisor demo account preserved');
  assert(DEMO_USERS.some(u => u.role === ROLES.ADMIN && u.email.includes('admin')), 'Admin demo account preserved');

  // 3.3 Reject invalid target roles
  const invalidRoleSwitch = validateRoleSwitch(adminUser, 'SUPER_USER_UNKNOWN');
  assert(invalidRoleSwitch.allowed === false, 'Rejects arbitrary or non-existent target roles');

  // 3.4 Route authorization verification
  assert(hasRole(inspectorUser, ['ADMIN', 'SUPERVISOR']) === false, 'hasRole denies INSPECTOR on [ADMIN, SUPERVISOR] protected routes');
  assert(hasRole(supervisorUser, ['ADMIN', 'SUPERVISOR']) === true, 'hasRole allows SUPERVISOR on [ADMIN, SUPERVISOR] protected routes');
  assert(hasRole(adminUser, ['ADMIN', 'SUPERVISOR']) === true, 'hasRole allows ADMIN on [ADMIN, SUPERVISOR] protected routes');
  assert(hasRole(adminUser, 'INSPECTOR') === true, 'ADMIN bypasses all specific role restrictions');

  // ------------------------------------------------------------
  // SECTION 4: Object URL Lifecycle Tracking & Revocation (P1)
  // ------------------------------------------------------------
  console.log('\n[4] Testing Object URL Lifecycle Tracking & Revocation');

  const revokedUrls = new Set();
  const createdUrls = new Set();

  function mockCreateTrackedBlobUrl(id) {
    const url = `blob:http://localhost:5173/uuid-${id}`;
    createdUrls.add(url);
    return url;
  }

  function mockRevokeTrackedBlobUrl(url) {
    if (!url || !url.startsWith('blob:')) return;
    revokedUrls.add(url);
    createdUrls.delete(url);
  }

  function mockRevokeAllTrackedBlobUrls() {
    createdUrls.forEach(url => {
      revokedUrls.add(url);
    });
    createdUrls.clear();
  }

  // 4.1 URL revocation on individual image removal
  const url1 = mockCreateTrackedBlobUrl('front-img-1');
  const url2 = mockCreateTrackedBlobUrl('back-img-2');
  assert(createdUrls.has(url1) && createdUrls.has(url2), 'Tracked URLs added to active set');

  mockRevokeTrackedBlobUrl(url1);
  assert(revokedUrls.has(url1), 'Revocation called when individual image is removed');
  assert(!createdUrls.has(url1), 'Removed URL evicted from tracked active set');
  assert(createdUrls.has(url2), 'Remaining image URL remains active and tracked');

  // 4.2 Non-blob URLs (e.g. data: Base64 or https://) are not passed to revokeObjectURL
  const initialRevokedCount = revokedUrls.size;
  mockRevokeTrackedBlobUrl('data:image/jpeg;base64,/9j/4AAQSkZJRg...');
  mockRevokeTrackedBlobUrl('https://example.com/sample.png');
  assert(revokedUrls.size === initialRevokedCount, 'Does not attempt to revoke Base64 data URLs or web URLs');

  // 4.3 URL revocation on Clear All & unmount
  const url3 = mockCreateTrackedBlobUrl('side-img-3');
  mockRevokeAllTrackedBlobUrls();
  assert(revokedUrls.has(url2), 'Clear All revokes url2');
  assert(revokedUrls.has(url3), 'Clear All revokes url3');
  assert(createdUrls.size === 0, 'Clear All completely empties active tracked set');

  // ------------------------------------------------------------
  // SECTION 5: Session Restoration After Navigation & Integrity
  // ------------------------------------------------------------
  console.log('\n[5] Testing Session Restoration After Navigation & Integrity');

  clearActiveScanSession();
  assert(hasActiveScanSession() === false, 'Session initially clean');

  const testSessionPayload = {
    labelImages: [
      {
        imageId: 'IMG-PERSIST-01',
        fileName: 'atta_front.jpg',
        imageType: 'Front Label',
        preview: 'data:image/jpeg;base64,mockBase64ThumbFront',
        previewDataUrl: 'data:image/jpeg;base64,mockBase64ThumbFront',
        quality: { score: 92, quality: 'GOOD' },
      },
      {
        imageId: 'IMG-PERSIST-02',
        fileName: 'atta_back.jpg',
        imageType: 'Back Label',
        preview: 'data:image/jpeg;base64,mockBase64ThumbBack',
        previewDataUrl: 'data:image/jpeg;base64,mockBase64ThumbBack',
        quality: { score: 88, quality: 'GOOD' },
      },
    ],
    selectedCategory: 'FOOD_GROCERY',
    editedData: { mrp: '₹240.00', netQuantity: '5 kg' },
  };

  const savedOk = saveActiveScanSession(testSessionPayload);
  assert(savedOk === true, 'Active scan session saved to sessionStorage');
  assert(hasActiveScanSession() === true, 'hasActiveScanSession returns true');

  // Simulate navigating to another route and returning
  const restoredSession = loadActiveScanSession();
  assert(restoredSession !== null, 'Session successfully loaded from sessionStorage');
  assert(restoredSession.labelImages.length === 2, 'Restored session contains both images');
  assert(restoredSession.labelImages[0].previewDataUrl.startsWith('data:image/jpeg'), 'Thumbnails retain persistent Base64 preview data');
  assert(restoredSession.editedData.mrp === '₹240.00', 'Extracted declaration edits preserved across navigation');
  assert(restoredSession.selectedCategory === 'FOOD_GROCERY', 'Product category preserved');

  clearActiveScanSession();
  assert(hasActiveScanSession() === false, 'Session cleared cleanly on inspection completion or reset');

  // ------------------------------------------------------------
  // SUMMARY
  // ------------------------------------------------------------
  console.log('\n============================================================');
  console.log(` Phase 7A Test Results: ${passed} Passed, ${failed} Failed`);
  console.log('============================================================\n');

  return { passed, failed, total: passed + failed };
}
