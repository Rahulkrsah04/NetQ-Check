import { useState } from 'react';
import { User, Bell, Shield, Database, Save, ScrollText, UserCheck } from 'lucide-react';
import { Link } from 'react-router-dom';
import Button from '../components/ui/Button';
import { useAuth } from '../contexts/AuthContext';
import { getUiPreferences, saveUiPreferences } from '../services/preferences/uiPreferences';
import toast from 'react-hot-toast';

export default function Settings() {
  const { user, switchRole, checkRole, canSwitchRole, getPermittedTargetRoles, ROLES } = useAuth();
  const initialPrefs = getUiPreferences();
  const [ocrProvider, setOcrProvider] = useState(initialPrefs.defaultOcrEngine);
  const [notifications, setNotifications] = useState(initialPrefs.nonComplianceAlerts);
  const [saving, setSaving] = useState(false);

  const handleSave = () => {
    setSaving(true);
    try {
      const saved = saveUiPreferences({
        defaultOcrEngine: ocrProvider,
        nonComplianceAlerts: notifications,
      });
      setOcrProvider(saved.defaultOcrEngine);
      setNotifications(saved.nonComplianceAlerts);
      toast.success('Platform preferences saved cleanly');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="max-w-3xl animate-fade-in space-y-6">
      <div className="page-header">
        <div>
          <h1 className="page-title">Platform Settings & Administration</h1>
          <p className="page-desc">Manage account identity, platform preferences and database configurations</p>
        </div>
      </div>

      <div className="space-y-5">
        {/* Profile */}
        <div className="card">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              <User className="w-4 h-4 text-[#0F766E] dark:text-[#2DD4BF]" />
              <h2 className="section-title text-sm">Authenticated Inspector Profile</h2>
            </div>
            <span className="text-xs font-bold text-[var(--text-primary)] bg-[var(--bg-elevated)] px-2.5 py-1 rounded border border-[var(--color-border)]">
              Active Role: {user?.role || 'INSPECTOR'}
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="form-label">Full Name</label>
              <input className="form-input text-xs" defaultValue={user?.displayName || 'Raj Kumar'} disabled />
            </div>
            <div>
              <label className="form-label">Government Email</label>
              <input className="form-input text-xs" defaultValue={user?.email || 'inspector@netqcheck.gov.in'} disabled />
            </div>
            <div>
              <label className="form-label">Role Designation</label>
              <input className="form-input text-xs" defaultValue={user?.designation || 'Legal Metrology Inspector'} disabled />
            </div>
            <div>
              <label className="form-label">Enforcement Division</label>
              <input className="form-input text-xs" defaultValue={user?.organization || 'Department of Consumer Affairs'} disabled />
            </div>
          </div>

          {/* Role Authority Management with Strict RBAC Controls */}
          <div className="mt-4 p-4 bg-[var(--bg-secondary)] rounded-lg border border-[var(--color-border)]">
            <div className="flex items-center justify-between flex-wrap gap-3">
              <div>
                <div className="text-xs font-bold text-[var(--text-primary)] flex items-center gap-1.5">
                  <UserCheck className="w-4 h-4 text-[#0F766E] dark:text-[#2DD4BF]" />
                  <span>Authority Designation:</span>
                  <span className="px-2 py-0.5 bg-[#0F766E]/10 dark:bg-[#0F766E]/25 text-[var(--text-primary)] border border-[#0F766E]/30 dark:border-[#2DD4BF]/35 font-extrabold rounded text-[11px]">
                    {user?.role || ROLES.INSPECTOR}
                  </span>
                </div>
                <p className="text-[11px] text-[var(--text-secondary)] mt-1 max-w-md">
                  {canSwitchRole()
                    ? 'Administrative privilege delegation & role test switcher (explicit confirmation required).'
                    : 'Field Inspectors have fixed statutory authority. Privilege elevation is restricted; please sign in with Supervisor or Admin credentials.'}
                </p>
              </div>

              {canSwitchRole() ? (
                <div className="flex items-center gap-2">
                  <label htmlFor="settings-role-select" className="text-[11px] font-semibold text-[var(--text-secondary)]">
                    Delegated Role:
                  </label>
                  <select
                    id="settings-role-select"
                    value={user?.role || ROLES.ADMIN}
                    onChange={(e) => {
                      const targetRole = e.target.value;
                      if (targetRole !== user?.role) {
                        const confirmed = window.confirm(
                          `Confirm Role Delegation:\n\nAre you sure you want to switch your active session authority from ${user?.role} to ${targetRole}?\n\nIf you delegate to INSPECTOR, supervisory and audit privileges will be locked.`
                        );
                        if (confirmed) {
                          switchRole(targetRole);
                        }
                      }
                    }}
                    className="form-input text-xs font-semibold text-[var(--text-primary)] bg-[var(--bg-main)] py-1.5 px-3 w-44 rounded-lg border-[var(--color-border)]"
                  >
                    {getPermittedTargetRoles().map((role) => (
                      <option key={role} value={role}>
                        {role === ROLES.ADMIN
                          ? 'ADMIN (Full Access)'
                          : role === ROLES.SUPERVISOR
                          ? 'SUPERVISOR (Enforcement)'
                          : 'INSPECTOR (Delegated)'}
                      </option>
                    ))}
                  </select>
                </div>
              ) : (
                <div className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-[var(--bg-elevated)] text-[var(--text-secondary)] border border-[var(--color-border)] rounded-lg text-xs font-semibold select-none">
                  <Shield className="w-3.5 h-3.5 text-[var(--text-secondary)]" />
                  <span>Privilege Elevation Locked</span>
                </div>
              )}
            </div>

            {/* Regulatory prototype boundary notice */}
            <div className="mt-3 pt-2.5 border-t border-[var(--color-border)] text-[10px] text-[var(--text-secondary)] leading-normal">
              Notice: Authority roles and statutory permissions are verified server-side via signed JWT sessions on the Flask API.
            </div>
          </div>
        </div>

        {/* Audit Log Shortcut for Admins & Supervisors */}
        {checkRole([ROLES.ADMIN, ROLES.SUPERVISOR]) && (
          <div className="card bg-[var(--bg-secondary)] border border-[var(--color-border)] p-4 flex items-center justify-between flex-wrap gap-3">
            <div className="flex items-center gap-3">
              <ScrollText className="w-6 h-6 text-[#0F766E] dark:text-[#2DD4BF] flex-shrink-0" />
              <div>
                <h3 className="text-sm font-bold text-[var(--text-primary)]">Statutory Audit Trail Logs</h3>
                <p className="text-xs text-[var(--text-secondary)]">Access immutable system audit trail for legal compliance verification</p>
              </div>
            </div>
            <Link to="/audit" className="btn btn-primary btn-sm flex items-center gap-1.5">
              Open Audit Logs
            </Link>
          </div>
        )}

        {/* OCR Settings */}
        <div className="card">
          <div className="flex items-center gap-2 mb-4">
            <Database className="w-4 h-4 text-[#0F766E] dark:text-[#2DD4BF]" />
            <h2 className="section-title text-sm">OCR Vision &amp; Extraction Configuration</h2>
          </div>
          <div>
            <label htmlFor="ocr-provider-select" className="form-label">Default OCR Pipeline Engine</label>
            <select
              id="ocr-provider-select"
              className="form-input text-xs"
              value={ocrProvider}
              onChange={e => setOcrProvider(e.target.value)}
            >
              <option value="python_opencv">Python OCR + OpenCV Pipeline (Recommended)</option>
              <option value="browser_js">Browser Canvas (JS) + Tesseract.js (Client-side)</option>
            </select>
            <p className="text-xs text-[var(--text-secondary)] mt-1.5">
              Sets the default preprocessing &amp; OCR engine pre-selected on the Scan Product workspace.
            </p>
          </div>
        </div>

        {/* Notifications */}
        <div className="card">
          <div className="flex items-center gap-2 mb-4">
            <Bell className="w-4 h-4 text-[#0F766E] dark:text-[#2DD4BF]" />
            <h2 className="section-title text-sm">Compliance Notifications</h2>
          </div>
          <div className="flex items-center justify-between gap-4">
            <div>
              <div className="text-sm font-medium text-[var(--text-primary)]">Non-Compliance Alerts</div>
              <div className="text-xs text-[var(--text-secondary)]">Trigger alert notification when evaluated products are flagged Non-Compliant</div>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={notifications}
              aria-label="Toggle Non-Compliance Alerts"
              id="notifications-toggle"
              onClick={() => setNotifications(!notifications)}
              className={`w-11 h-6 rounded-full transition-colors relative flex-shrink-0 ${notifications ? 'bg-[#0F766E]' : 'bg-slate-300 dark:bg-slate-700'}`}
            >
              <span className={`absolute top-0.5 left-0.5 w-5 h-5 bg-white rounded-full shadow transition-transform ${notifications ? 'translate-x-5' : 'translate-x-0'}`} />
            </button>
          </div>
        </div>

        {/* Database & Repository Architecture */}
        <div className="card">
          <div className="flex items-center gap-2 mb-4">
            <Shield className="w-4 h-4 text-[#0F766E] dark:text-[#2DD4BF]" />
            <h2 className="section-title text-sm">Database & Repository Architecture</h2>
          </div>
          <div className="space-y-2 text-xs">
            <div className="flex justify-between py-2 border-b border-[var(--color-border)]">
              <span className="text-[var(--text-secondary)]">Repository Mode</span>
              <span className="text-[var(--text-primary)] font-bold">Flask REST API + SQLite (Single Source of Truth)</span>
            </div>
            <div className="flex justify-between py-2 border-b border-[var(--color-border)]">
              <span className="text-[var(--text-secondary)]">Image Evidence Storage</span>
              <span className="text-emerald-700 dark:text-emerald-300 font-semibold">Server Filesystem + SHA-256 Verification</span>
            </div>
            <div className="flex justify-between py-2">
              <span className="text-[var(--text-secondary)]">Rule Engine Version</span>
              <span className="text-[var(--text-primary)] font-mono font-bold">PC_RULES_2011_V1 (Engine v3.0.0)</span>
            </div>
          </div>
        </div>

        {/* Save Button */}
        <div className="flex justify-end">
          <Button variant="primary" icon={Save} loading={saving} onClick={handleSave} id="save-settings-btn">
            Save Settings
          </Button>
        </div>
      </div>
    </div>
  );
}
