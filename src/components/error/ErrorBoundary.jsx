// ============================================================
// NetQ Check — Enterprise React Error Boundary
// Catches rendering exceptions gracefully, displays recovery UI,
// preserves active scan session in sessionStorage, and prevents WSOD.
// ============================================================

import { Component } from 'react';
import { ShieldAlert, RefreshCw, LayoutDashboard } from 'lucide-react';

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = {
      hasError: false,
      error: null,
      errorInfo: null,
    };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, errorInfo) {
    this.setState({ errorInfo });
    // Log diagnostic error without exposing user session credentials or PII
    const boundaryName = this.props.name || 'ApplicationBoundary';
    console.error(`[NetQ ErrorBoundary: ${boundaryName}] Caught error:`, {
      message: error?.message,
      name: error?.name,
      componentStack: errorInfo?.componentStack?.slice(0, 1000),
    });

    if (typeof this.props.onError === 'function') {
      try {
        this.props.onError(error, errorInfo);
      } catch {
        // Ignore downstream error callback failures inside ErrorBoundary
      }
    }
  }

  handleReload = () => {
    // Preserve existing sessionStorage session during recovery
    this.setState({ hasError: false, error: null, errorInfo: null });
    if (typeof this.props.onReset === 'function') {
      try {
        this.props.onReset();
      } catch {
        // Ignore reset hook failures during recovery
      }
    }
  };

  handleGoDashboard = () => {
    this.setState({ hasError: false, error: null, errorInfo: null });
    if (typeof window !== 'undefined') {
      window.location.hash = '#/dashboard';
    }
  };

  render() {
    if (this.state.hasError) {
      if (typeof this.props.fallback === 'function') {
        return this.props.fallback({
          error: this.state.error,
          errorInfo: this.state.errorInfo,
          reload: this.handleReload,
        });
      }

      if (this.props.fallback) {
        return this.props.fallback;
      }

      const boundaryTitle = this.props.title || 'Inspection Interface Encountered an Issue';

      return (
        <div className="p-6 sm:p-8 max-w-2xl mx-auto my-8 bg-white dark:bg-slate-800 rounded-2xl shadow-xl border border-red-200 dark:border-red-900/50 text-center animate-fade-in">
          <div className="inline-flex p-4 bg-red-50 dark:bg-red-900/30 text-red-600 dark:text-red-400 rounded-2xl mb-4 shadow-xs">
            <ShieldAlert className="w-10 h-10" />
          </div>

          <h2 className="text-xl sm:text-2xl font-bold text-slate-900 dark:text-white mb-2">
            {boundaryTitle}
          </h2>

          <p className="text-sm text-slate-600 dark:text-slate-300 mb-6 max-w-lg mx-auto leading-relaxed">
            An unexpected error occurred while processing or displaying this section.
            Your active session and saved inspection data remain securely preserved.
          </p>

          <div className="flex flex-wrap items-center justify-center gap-3 mb-6">
            <button
              onClick={this.handleReload}
              id="error-boundary-reload-btn"
              className="flex items-center gap-2 px-5 py-2.5 bg-teal-600 hover:bg-teal-700 text-white font-semibold text-xs rounded-xl shadow-md transition-all active:scale-95"
            >
              <RefreshCw className="w-4 h-4" />
              <span>Reload Inspection</span>
            </button>

            <button
              onClick={this.handleGoDashboard}
              id="error-boundary-dashboard-btn"
              className="flex items-center gap-2 px-5 py-2.5 bg-slate-100 hover:bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200 font-semibold text-xs rounded-xl transition-all"
            >
              <LayoutDashboard className="w-4 h-4" />
              <span>Return to Dashboard</span>
            </button>
          </div>

          {/* Diagnostic Details Accordion */}
          {this.state.error && (
            <details className="text-left bg-slate-50 dark:bg-slate-900 rounded-xl p-3 border border-slate-200 dark:border-slate-700">
              <summary className="text-xs font-semibold text-slate-600 dark:text-slate-400 cursor-pointer hover:text-teal-600 select-none">
                View Diagnostic Information
              </summary>
              <div className="mt-2 text-[11px] font-mono text-red-600 dark:text-red-400 overflow-x-auto whitespace-pre-wrap max-h-40 p-2 bg-white dark:bg-slate-950 rounded border border-slate-200 dark:border-slate-800">
                {this.state.error.toString()}
              </div>
            </details>
          )}
        </div>
      );
    }

    return this.props.children;
  }
}
