import { AlertTriangle, RotateCw } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";
import { Button } from "./Button";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  errorMessage: string;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, errorMessage: "" };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, errorMessage: error?.message || "An unexpected UI error occurred." };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Intentionally avoid sending telemetry or logging employee data externally.
  }

  render() {
    if (!this.state.hasError) return this.props.children;
    return (
      <div className="flex min-h-screen items-center justify-center bg-background p-6 text-foreground">
        <div className="w-full max-w-md rounded-xl border border-border bg-card p-6 shadow-sm">
          <div className="flex items-center gap-2.5 text-destructive">
            <AlertTriangle className="h-5 w-5" aria-hidden />
            <h1 className="text-base font-semibold">Something went wrong</h1>
          </div>
          <p className="mt-2 text-xs text-muted-foreground">
            INTEK-PI encountered an unexpected display error. Your local database and original files are safe.
          </p>
          <pre className="mt-3 max-h-28 overflow-auto rounded bg-muted/50 p-2 font-mono text-[11px] text-muted-foreground">
            {this.state.errorMessage}
          </pre>
          <div className="mt-4 flex justify-end gap-2">
            <Button size="sm" onClick={() => window.location.reload()}>
              <RotateCw className="h-3.5 w-3.5" />
              Reload INTEK-PI
            </Button>
          </div>
        </div>
      </div>
    );
  }
}
