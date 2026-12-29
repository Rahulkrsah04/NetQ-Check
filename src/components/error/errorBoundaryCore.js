// ============================================================
// NetQ Check — Error Boundary Core Logic
// Headless and isomorphic error boundary state machine & recovery handler
// ============================================================

export class ErrorBoundaryCore {
  constructor(props = {}) {
    this.props = props;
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
    this.state = {
      ...this.state,
      hasError: true,
      error,
      errorInfo,
    };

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
        // Ignore downstream error callback failures inside ErrorBoundaryCore
      }
    }
  }

  handleReload = () => {
    this.state = { hasError: false, error: null, errorInfo: null };
    if (typeof this.props.onReset === 'function') {
      try {
        this.props.onReset();
      } catch {
        // Ignore reset hook failures during recovery
      }
    }
  };

  handleGoDashboard = () => {
    this.state = { hasError: false, error: null, errorInfo: null };
    if (typeof window !== 'undefined') {
      window.location.hash = '#/dashboard';
    }
  };
}
