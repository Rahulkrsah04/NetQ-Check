// ============================================================
// NetQ Check — Managed Image Object URL Lifecycle Store
// Retains in-memory File/Blob references across route navigation
// so EvidenceViewer displays original quality images without
// bloating localStorage with multi-MB Base64 strings.
// ============================================================

const imageRegistry = new Map(); // imageId -> { file, objectUrl, fallbackDataUrl }

export function registerManagedImage(imageId, file, fallbackDataUrl = null) {
  if (!imageId) return '';

  const existing = imageRegistry.get(imageId);
  if (existing && existing.file === file && existing.objectUrl) {
    return existing.objectUrl;
  }

  if (existing?.objectUrl && typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
    try {
      URL.revokeObjectURL(existing.objectUrl);
    } catch { /* best-effort cleanup; failure is non-fatal */ }
  }

  let objectUrl = '';
  if (file && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
    try {
      objectUrl = URL.createObjectURL(file);
    } catch {
      objectUrl = '';
    }
  }

  imageRegistry.set(imageId, {
    file: file || null,
    objectUrl,
    fallbackDataUrl: fallbackDataUrl || null,
  });

  return objectUrl || fallbackDataUrl || '';
}

export function getManagedImageUrl(imageId) {
  if (!imageId) return null;
  const entry = imageRegistry.get(imageId);
  if (!entry) return null;
  if (!entry.objectUrl && entry.file && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
    try {
      entry.objectUrl = URL.createObjectURL(entry.file);
    } catch {
      entry.objectUrl = '';
    }
  }
  return entry.objectUrl || entry.fallbackDataUrl || null;
}

export function releaseManagedImage(imageId) {
  if (!imageId) return;
  const entry = imageRegistry.get(imageId);
  if (entry?.objectUrl && typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
    try {
      URL.revokeObjectURL(entry.objectUrl);
    } catch { /* best-effort cleanup; failure is non-fatal */ }
  }
  imageRegistry.delete(imageId);
}

export function releaseAllManagedImages() {
  for (const imageId of Array.from(imageRegistry.keys())) {
    releaseManagedImage(imageId);
  }
}

/**
 * Resolve a durable image URL for ComplianceResult / EvidenceViewer:
 * 1. Live managed object URL for the original uploaded File (same session)
 * 2. Persistent non-blob URL (data: / http: / asset path)
 * 3. Persisted fallback Data URL from scanRepository (survives page reload)
 */
export function resolvePersistentImageUrl({
  imageId = null,
  candidateUrl = null,
  fallbackUrl = null,
} = {}) {
  const managed = getManagedImageUrl(imageId);
  if (managed) return managed;

  if (candidateUrl && typeof candidateUrl === 'string' && !candidateUrl.startsWith('blob:')) {
    return candidateUrl;
  }

  if (fallbackUrl && typeof fallbackUrl === 'string' && !fallbackUrl.startsWith('blob:')) {
    return fallbackUrl;
  }

  return candidateUrl || fallbackUrl || null;
}
