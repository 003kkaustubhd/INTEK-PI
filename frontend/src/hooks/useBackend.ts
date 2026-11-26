import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { getBackendStatus, resetConnection, restartBackend } from "@/services/backend";
import { fetchHealth, fetchOverview, fetchSettings } from "@/services/api";

/** Polls the Rust shell until the backend is ready (or failed). */
export function useBackendStatus() {
  return useQuery({
    queryKey: ["backend-status"],
    queryFn: getBackendStatus,
    refetchInterval: (q) => (q.state.data?.state === "ready" ? 5000 : 700),
    retry: false,
  });
}

export function useBackendReady() {
  const status = useBackendStatus();
  return { status, ready: status.data?.state === "ready" };
}

export function useHealth() {
  const { ready } = useBackendReady();
  return useQuery({ queryKey: ["health"], queryFn: fetchHealth, enabled: ready, refetchInterval: 10_000, retry: false });
}

export function useOverview() {
  const { ready } = useBackendReady();
  return useQuery({ queryKey: ["overview"], queryFn: fetchOverview, enabled: ready, refetchInterval: 15_000, retry: false });
}

export function useAppSettings() {
  const { ready } = useBackendReady();
  return useQuery({ queryKey: ["settings"], queryFn: fetchSettings, enabled: ready, retry: false });
}

export function useRestartBackend() {
  const qc = useQueryClient();
  return useCallback(async () => {
    resetConnection();
    await restartBackend();
    await qc.invalidateQueries();
  }, [qc]);
}
