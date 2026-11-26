import { useState, type ReactNode } from "react";
import { ErrorState, LoadingState } from "@/components/common/States";
import { useBackendStatus, useHealth, useRestartBackend } from "@/hooks/useBackend";
import { isTauri } from "@/services/backend";
import { toast } from "@/stores/toastStore";

/**
 * Shows startup and failure states instead of the page whenever the backend is not usable.
 * The sidebar and header stay visible, so the UI never "crashes" when the backend does.
 */
export function BackendGate({ children }: { children: ReactNode }) {
  const status = useBackendStatus();
  const health = useHealth();
  const restart = useRestartBackend();
  const [restarting, setRestarting] = useState(false);

  const doRestart = async () => {
    setRestarting(true);
    try {
      await restart();
      toast.info("Restarting the backend…");
    } catch (e) {
      toast.error("Could not restart the backend", e instanceof Error ? e.message : String(e));
    } finally {
      setRestarting(false);
    }
  };

  if (status.isLoading) return <LoadingState label="Starting the local backend…" />;

  if (status.isError) {
    return <ErrorState title="Cannot talk to the desktop shell" message={String(status.error)} onRetry={() => status.refetch()} />;
  }

  const s = status.data;
  if (!s || s.state === "starting") return <LoadingState label="Starting the local backend…" />;

  if (s.state === "failed") {
    return (
      <ErrorState
        title="The local backend is not running"
        message={s.error}
        onRetry={isTauri() ? doRestart : () => status.refetch()}
        retryLabel={restarting ? "Restarting…" : isTauri() ? "Restart backend" : "Retry"}
      />
    );
  }

  if (health.isError) {
    return (
      <ErrorState
        title="Lost contact with the local backend"
        message="The backend stopped responding. Your data on disk is safe. Restart it to continue."
        onRetry={doRestart}
        retryLabel={restarting ? "Restarting…" : "Restart backend"}
      />
    );
  }

  return <>{children}</>;
}
