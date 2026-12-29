// ============================================================
// NetQ Check — Statutory Audit Trail Log Viewer
// Full system audit log viewing & filtering for ADMIN and SUPERVISOR roles
// ============================================================

import { useState, useEffect, useCallback } from 'react';
import BackendErrorBanner from '../components/ui/BackendErrorBanner';
import {
  classifyBackendError,
  fetchAuditLogsFromSQLite,
} from '../services/compliance/pythonComplianceService';
import { ScrollText, Search, ShieldCheck } from 'lucide-react';
import { format } from 'date-fns';

const ACTIONS = [
  'ALL',
  'LOGIN',
  'LOGOUT',
  'REGISTER',
  'ROLE_SWITCHED',
  'INSPECTION_SAVED',
  'DATA_EDITED',
  'REPORT_GENERATED',
  'FOLLOWUP_UPDATED',
  'FONT_CALIBRATION_SAVED',
  'LOCALSTORAGE_MIGRATED',
];

export default function AuditLogPage() {
  const [selectedAction, setSelectedAction] = useState('ALL');
  const [selectedEntityType, setSelectedEntityType] = useState('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [backendError, setBackendError] = useState(null);

  const loadAuditLogs = useCallback(async () => {
    setLoading(true);
    setBackendError(null);
    try {
      const items = await fetchAuditLogsFromSQLite({
        action: selectedAction,
        entityType: selectedEntityType,
        search: searchQuery,
      });
      setLogs(items);
    } catch (err) {
      setBackendError(classifyBackendError(err));
    } finally {
      setLoading(false);
    }
  }, [selectedAction, selectedEntityType, searchQuery]);

  useEffect(() => {
    loadAuditLogs();
  }, [loadAuditLogs]);

  return (
    <div className="animate-fade-in space-y-6 max-w-6xl">
      {/* Header */}
      <div className="page-header">
        <div>
          <div className="text-xs font-semibold text-[#0F766E] dark:text-[#2DD4BF] uppercase tracking-wider mb-0.5">
            Security & Statutory Compliance
          </div>
          <h1 className="page-title flex items-center gap-2">
            <ScrollText className="w-6 h-6 text-[#0F766E] dark:text-[#2DD4BF]" />
            Audit Trail Logs
          </h1>
          <p className="page-desc">Recorded activity logs for system operations and inspector actions</p>
        </div>
        <div className="bg-[var(--bg-elevated)] border border-[var(--color-border)] text-[var(--text-primary)] font-mono text-xs px-3 py-1.5 rounded-lg font-semibold flex items-center gap-1.5">
          <ShieldCheck className="w-4 h-4 text-[#0F766E] dark:text-[#2DD4BF]" />
          {logs.length} Total Audit Record(s)
        </div>
      </div>

      {/* Filter and Search Bar */}
      <div className="card p-4 space-y-3">
        <div className="flex flex-col md:flex-row gap-3 items-stretch md:items-center justify-between">
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-[var(--text-secondary)] absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Search by Audit ID, User, Action or Entity ID..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="form-input pl-9 text-xs"
            />
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <select
              value={selectedAction}
              onChange={(e) => setSelectedAction(e.target.value)}
              className="form-input text-xs font-medium text-[var(--text-primary)] py-1.5"
            >
              <option value="ALL">All Actions</option>
              {ACTIONS.filter(a => a !== 'ALL').map(act => (
                <option key={act} value={act}>{act}</option>
              ))}
            </select>

            <select
              value={selectedEntityType}
              onChange={(e) => setSelectedEntityType(e.target.value)}
              className="form-input text-xs font-medium text-[var(--text-primary)] py-1.5"
            >
              <option value="ALL">All Entity Types</option>
              <option value="USER">USER</option>
              <option value="PRODUCT">PRODUCT</option>
              <option value="SCAN">SCAN</option>
              <option value="ASSESSMENT">ASSESSMENT</option>
              <option value="REPORT">REPORT</option>
              <option value="SYSTEM">SYSTEM</option>
            </select>
          </div>
        </div>
      </div>

      {/* Audit Logs Table */}
      {backendError ? (
        <BackendErrorBanner error={backendError} onRetry={loadAuditLogs} />
      ) : loading ? (
        <div className="card py-12 text-center space-y-2.5">
          <div className="w-7 h-7 border-2 border-[#0F766E] border-t-transparent rounded-full animate-spin mx-auto" />
          <p className="text-xs text-[var(--text-secondary)]">Loading statutory audit logs from SQLite...</p>
        </div>
      ) : (
      <div className="card">
        {logs.length === 0 ? (
          <div className="text-center py-12">
            <ScrollText className="w-10 h-10 text-[var(--text-secondary)]/50 mx-auto mb-3" />
            <h3 className="font-semibold text-[var(--text-primary)] text-base">No Audit Records Found</h3>
            <p className="text-[var(--text-secondary)] text-xs mt-1">No log entries matched your filter parameters.</p>
          </div>
        ) : (
          <div className="overflow-x-auto -mx-6 px-6">
            <table className="data-table text-xs">
              <thead>
                <tr>
                  <th className="hidden lg:table-cell">Audit ID</th>
                  <th className="hidden sm:table-cell">Timestamp</th>
                  <th>User / Role</th>
                  <th>Action</th>
                  <th className="hidden md:table-cell">Entity</th>
                  <th className="hidden xl:table-cell">Entity ID</th>
                  <th className="hidden 2xl:table-cell">Metadata Context</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((log) => (
                  <tr key={log.auditId} className="hover:bg-[var(--bg-elevated)]/60">
                    <td className="hidden lg:table-cell font-mono text-[var(--text-primary)] font-bold text-[11px] whitespace-nowrap">{log.auditId}</td>
                    <td className="hidden sm:table-cell text-[var(--text-secondary)] font-mono text-[11px] whitespace-nowrap">
                      {format(new Date(log.timestamp), 'dd MMM yyyy, HH:mm:ss')}
                    </td>
                    <td>
                      <div className="font-bold text-[var(--text-primary)]">{log.userName}</div>
                      <div className="text-[10px] text-[var(--text-secondary)] font-semibold">{log.userRole}</div>
                    </td>
                    <td>
                      <span className={`inline-block px-2 py-0.5 rounded text-[10px] font-bold border whitespace-nowrap ${
                        log.action.includes('CREATED') || log.action === 'LOGIN' ? 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800/60' :
                        log.action.includes('LOGOUT') ? 'bg-[var(--bg-elevated)] text-[var(--text-secondary)] border-[var(--color-border)]' :
                        'bg-[#0F766E]/10 dark:bg-[#0F766E]/25 text-[var(--text-primary)] border-[#0F766E]/30 dark:border-[#2DD4BF]/35'
                      }`}>
                        {log.action}
                      </span>
                    </td>
                    <td className="hidden md:table-cell">
                      <span className="font-mono font-semibold text-[var(--text-primary)]">{log.entityType}</span>
                    </td>
                    <td className="hidden xl:table-cell">
                      <span className="font-mono text-[var(--text-secondary)] text-[11px]">{log.entityId}</span>
                    </td>
                    <td className="hidden 2xl:table-cell">
                      <pre className="text-[10px] font-mono text-[var(--text-secondary)] bg-[var(--bg-main)] p-1.5 rounded border border-[var(--color-border)] max-w-[200px] truncate">
                        {JSON.stringify(log.metadata)}
                      </pre>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      )}
    </div>
  );
}
