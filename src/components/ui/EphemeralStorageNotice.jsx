import { AlertCircle } from 'lucide-react';

export default function EphemeralStorageNotice() {
  return (
    <div role="note" className="flex items-start gap-2 p-3 mb-4 rounded-lg border border-amber-200 dark:border-amber-800/60 bg-amber-50 dark:bg-amber-950/40 text-xs text-amber-900 dark:text-amber-200">
      <AlertCircle className="w-4 h-4 flex-shrink-0" aria-hidden="true" />
      <span><strong>Free demo storage:</strong> Accounts, inspection history and images can reset when the server sleeps or restarts. Export reports before leaving; do not use this demo for permanent records.</span>
    </div>
  );
}
