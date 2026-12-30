/**
 * Display a current declaration without resurrecting rejected or missing OCR.
 * originalValue is historical evidence, not the accepted declaration value.
 */
export function getDisplayValue(field, fallback = '—') {
  if (field === null || field === undefined) return fallback;
  if (typeof field === 'object') {
    if (field.rejectedAsNoise || field.status === 'REJECTED_NOISE' || field.status === 'NOT_DETECTED') return fallback;
    for (const candidate of [field.normalizedValue, field.value]) {
      if (candidate !== null && candidate !== undefined && String(candidate).trim() !== '') {
        return String(candidate).trim();
      }
    }
    return fallback;
  }
  const text = String(field).trim();
  return text || fallback;
}

/** Image IDs are authoritative; type is only a legacy fallback. */
export function findResultEvidenceImage(images = [], targetId, targetType) {
  if (targetId) {
    return images.find(img => img.imageId === targetId || img.logicalImageId === targetId);
  }
  if (targetType) {
    const matching = images.filter(img => img.imageType === targetType);
    if (matching.length === 1) return matching[0];
  }
  return undefined;
}
