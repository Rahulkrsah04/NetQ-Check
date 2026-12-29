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

export function normalizeOcrEnginePreference(value) {
  if (value === 'browser_js' || value === 'tesseract') return 'browser_js';
  return 'python_opencv';
}

export function getUiPreferences() {
  if (typeof window === 'undefined' || !window.localStorage) {
    return { ...DEFAULT_UI_PREFERENCES };
  }
  try {
    const raw = window.localStorage.getItem(UI_PREFERENCES_KEY);
    if (!raw) return { ...DEFAULT_UI_PREFERENCES };
    const parsed = JSON.parse(raw);
    return {
      defaultOcrEngine: normalizeOcrEnginePreference(parsed?.defaultOcrEngine),
      nonComplianceAlerts:
        typeof parsed?.nonComplianceAlerts === 'boolean'
          ? parsed.nonComplianceAlerts
          : DEFAULT_UI_PREFERENCES.nonComplianceAlerts,
    };
  } catch {
    return { ...DEFAULT_UI_PREFERENCES };
  }
}

export function saveUiPreferences(nextPrefs = {}) {
  const normalized = {
    defaultOcrEngine: normalizeOcrEnginePreference(nextPrefs?.defaultOcrEngine),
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
