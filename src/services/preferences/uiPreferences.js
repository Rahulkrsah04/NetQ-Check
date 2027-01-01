// ============================================================
// NetQ Check — Non-Sensitive UI Preferences Store
// Persists user interface defaults (default OCR engine mode and alert toggle).
// Never stores authentication tokens, credentials, or business data.
// ============================================================

export const UI_PREFERENCES_KEY = 'netq_ui_preferences';

export const DEFAULT_UI_PREFERENCES = {
  defaultOcrEngine: 'python_opencv',
  nonComplianceAlerts: true,
};

export function normalizeOcrEnginePreference() {
  // Retire all older browser OCR preferences.
  return DEFAULT_UI_PREFERENCES.defaultOcrEngine;
}

export function getUiPreferences() {
  if (typeof window === 'undefined' || !window.localStorage) {
    return { ...DEFAULT_UI_PREFERENCES };
  }
  try {
    const raw = window.localStorage.getItem(UI_PREFERENCES_KEY);
    if (!raw) return { ...DEFAULT_UI_PREFERENCES };
    const parsed = JSON.parse(raw);
    const normalized = {
      defaultOcrEngine: normalizeOcrEnginePreference(),
      nonComplianceAlerts:
        typeof parsed?.nonComplianceAlerts === 'boolean'
          ? parsed.nonComplianceAlerts
          : DEFAULT_UI_PREFERENCES.nonComplianceAlerts,
    };
    if (parsed?.defaultOcrEngine !== normalized.defaultOcrEngine) {
      try { window.localStorage.setItem(UI_PREFERENCES_KEY, JSON.stringify(normalized)); } catch { /* Storage may be read-only. */ }
    }
    return normalized;
  } catch {
    return { ...DEFAULT_UI_PREFERENCES };
  }
}

export function saveUiPreferences(nextPrefs = {}) {
  const normalized = {
    defaultOcrEngine: normalizeOcrEnginePreference(),
    nonComplianceAlerts: Boolean(nextPrefs?.nonComplianceAlerts),
  };
  if (typeof window !== 'undefined' && window.localStorage) {
    try {
      window.localStorage.setItem(UI_PREFERENCES_KEY, JSON.stringify(normalized));
    } catch {
      // Ignore storage quota / private mode restrictions safely
    }
  }
  return normalized;
}
