import { CheckCircle, XCircle, AlertTriangle, MinusCircle } from 'lucide-react';
import { getStatusConfig } from '../../services/complianceEngine';

/**
 * StatusBadge — renders colored status pill for compliance/scan statuses
 */
function getStatusStyles(status) {
  switch (status) {
    case 'PASS':
    case 'COMPLIANT':
      return {
        bg: 'bg-emerald-50 dark:bg-emerald-950/50 border border-emerald-200 dark:border-emerald-800/70',
        text: 'text-emerald-700 dark:text-emerald-300',
        dot: 'bg-emerald-600 dark:bg-emerald-400',
      };
    case 'FAIL':
    case 'NON_COMPLIANT':
      return {
        bg: 'bg-red-50 dark:bg-red-950/50 border border-red-200 dark:border-red-800/70',
        text: 'text-red-700 dark:text-red-300',
        dot: 'bg-red-600 dark:bg-red-400',
      };
    case 'REVIEW':
    case 'NEEDS_REVIEW':
      return {
        bg: 'bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800/70',
        text: 'text-amber-700 dark:text-amber-300',
        dot: 'bg-amber-500 dark:bg-amber-400',
      };
    default:
      return {
        bg: 'bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700',
        text: 'text-slate-600 dark:text-slate-300',
        dot: 'bg-slate-400 dark:bg-slate-400',
      };
  }
}

export function StatusBadge({ status, size = 'md' }) {
  const config = getStatusConfig(status);
  const styles = getStatusStyles(status);
  const sizeClasses = size === 'sm' ? 'text-xs px-2 py-0.5' : size === 'lg' ? 'text-sm px-3 py-1.5' : 'text-xs px-2.5 py-1';
  const dotSize = size === 'lg' ? 'w-2.5 h-2.5' : 'w-2 h-2';

  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full font-semibold ${styles.bg} ${styles.text} ${sizeClasses}`}>
      <span className={`rounded-full ${styles.dot} ${dotSize}`} />
      {config.label}
    </span>
  );
}

/**
 * StatusIcon — renders appropriate icon for status
 */
export function StatusIcon({ status, className = 'w-5 h-5' }) {
  if (status === 'PASS' || status === 'COMPLIANT') return <CheckCircle className={`${className} text-emerald-600 dark:text-emerald-400`} />;
  if (status === 'FAIL' || status === 'NON_COMPLIANT') return <XCircle className={`${className} text-red-600 dark:text-red-400`} />;
  if (status === 'REVIEW' || status === 'NEEDS_REVIEW') return <AlertTriangle className={`${className} text-amber-600 dark:text-amber-400`} />;
  return <MinusCircle className={`${className} text-slate-400`} />;
}

/**
 * OverallStatusCard — large result banner for the compliance result page
 */
export function OverallStatusCard({ status, summary }) {
  const config = getStatusConfig(status);
  const styles = getStatusStyles(status);
  const borderColor = status === 'COMPLIANT'
    ? 'border-emerald-200 dark:border-emerald-800/60'
    : status === 'NON_COMPLIANT'
      ? 'border-red-200 dark:border-red-800/60'
      : 'border-amber-200 dark:border-amber-800/60';
  const bgColor = status === 'COMPLIANT'
    ? 'bg-emerald-50/70 dark:bg-emerald-950/30'
    : status === 'NON_COMPLIANT'
      ? 'bg-red-50/70 dark:bg-red-950/30'
      : 'bg-amber-50/70 dark:bg-amber-950/30';

  return (
    <div className={`rounded-lg border ${borderColor} ${bgColor} p-5`}>
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div className="flex items-center gap-3">
          <StatusIcon status={status} className="w-8 h-8" />
          <div>
            <div className="text-xs font-semibold text-[var(--text-secondary)] uppercase tracking-wider mb-0.5">Overall Screening Result</div>
            <div className={`text-xl font-bold ${styles.text}`}>{config.label}</div>
          </div>
        </div>
        <div className="flex gap-4 text-sm">
          <div className="text-center">
            <div className="text-2xl font-bold text-emerald-700 dark:text-emerald-300">{summary.pass}</div>
            <div className="text-[var(--text-secondary)] text-xs">Passed</div>
          </div>
          <div className="text-center">
            <div className="text-2xl font-bold text-red-700 dark:text-red-300">{summary.fail}</div>
            <div className="text-[var(--text-secondary)] text-xs">Failed</div>
          </div>
          <div className="text-center">
            <div className="text-2xl font-bold text-amber-700 dark:text-amber-300">{summary.review}</div>
            <div className="text-[var(--text-secondary)] text-xs">Review</div>
          </div>
          <div className="text-center">
            <div className="text-2xl font-bold text-[var(--text-primary)]">{summary.total}</div>
            <div className="text-[var(--text-secondary)] text-xs">Total</div>
          </div>
        </div>
      </div>
    </div>
  );
}
