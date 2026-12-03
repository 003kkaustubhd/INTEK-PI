import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Bell,
  CheckCheck,
  Cpu,
  FlaskConical,
  Play,
  Power,
  Sparkles,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { EmptyState, ErrorState, LoadingState, StatusPill } from "@/components/common/States";
import { useBackendReady } from "@/hooks/useBackend";
import {
  deleteAutomationRecipe,
  fetchAutomationExceptions,
  fetchAutomationRecipes,
  fetchAutomationRuns,
  fetchExportProfiles,
  fetchNotifications,
  fetchWorkerHealth,
  installWorkerService,
  markAllNotificationsRead,
  resolveAutomationException,
  runAutomationRecipe,
  uninstallWorkerService,
  updateAutomationRecipe,
  type AutomationRun,
} from "@/services/api";
import { toast } from "@/stores/toastStore";
import { RecipeWizard } from "./RecipeWizard";

function runTone(status: string): "ok" | "warn" | "error" | "neutral" {
  if (status === "completed") return "ok";
  if (status === "completed_with_warnings" || status === "skipped_offline" || status === "paused_auth") return "warn";
  if (status === "failed") return "error";
  return "neutral";
}

export function AutomationPage() {
  const { ready } = useBackendReady();
  const qc = useQueryClient();
  const [tab, setTab] = useState<"recipes" | "history" | "exceptions" | "notifications">("recipes");
  const [showWizard, setShowWizard] = useState(false);
  const [selectedRun, setSelectedRun] = useState<AutomationRun | null>(null);

  const recipesQ = useQuery({ queryKey: ["automation-recipes"], queryFn: fetchAutomationRecipes, enabled: ready, retry: false });
  const runsQ = useQuery({ queryKey: ["automation-runs"], queryFn: fetchAutomationRuns, enabled: ready, retry: false });
  const excQ = useQuery({ queryKey: ["automation-exceptions"], queryFn: () => fetchAutomationExceptions("open"), enabled: ready, retry: false });
  const notifQ = useQuery({ queryKey: ["automation-notifications"], queryFn: fetchNotifications, enabled: ready, retry: false });
  const workerQ = useQuery({ queryKey: ["automation-worker"], queryFn: fetchWorkerHealth, enabled: ready, retry: false });
  const exportProfilesQ = useQuery({ queryKey: ["export-profiles"], queryFn: fetchExportProfiles, enabled: ready, retry: false });

  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ["automation-recipes"] });
    void qc.invalidateQueries({ queryKey: ["automation-runs"] });
    void qc.invalidateQueries({ queryKey: ["automation-exceptions"] });
    void qc.invalidateQueries({ queryKey: ["automation-notifications"] });
    void qc.invalidateQueries({ queryKey: ["automation-worker"] });
    void qc.invalidateQueries({ queryKey: ["export-profiles"] });
    void qc.invalidateQueries({ queryKey: ["overview"] });
  };

  const toggleRecipe = useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) => updateAutomationRecipe(id, { enabled }),
    onSuccess: (r) => {
      invalidate();
      toast.info(r.enabled ? `Enabled ${r.name}` : `Disabled ${r.name}`);
    },
  });

  const updateRecipeExports = useMutation({
    mutationFn: ({ id, exportsCfg, profileIds }: { id: number; exportsCfg: Record<string, unknown>; profileIds: number[] }) =>
      updateAutomationRecipe(id, { exports: { ...exportsCfg, profile_ids: profileIds } }),
    onSuccess: () => {
      invalidate();
      toast.success(
        "Linked export profiles updated",
        "Cloud exports (e.g. Looker Studio) will pause in Integrations → Awaiting approval for your 1-click permission.",
      );
    },
    onError: (e) => toast.error("Could not update export profiles", e instanceof Error ? e.message : String(e)),
  });

  const removeRecipe = useMutation({
    mutationFn: deleteAutomationRecipe,
    onSuccess: () => {
      invalidate();
      toast.success("Recipe deleted");
    },
  });

  const runMut = useMutation({
    mutationFn: ({ id, dryRun }: { id: number; dryRun: boolean }) => runAutomationRecipe(id, dryRun),
    onSuccess: (run) => {
      invalidate();
      setSelectedRun(run);
      setTab("history");
      toast.success(
        `${run.dry_run ? "Dry run" : "Run"} finished (${run.status})`,
        `${run.files_processed} processed · ${run.files_quarantined} quarantined · ${run.outputs.length} report(s)`,
      );
    },
    onError: (e) => toast.error("Run failed", e instanceof Error ? e.message : String(e)),
  });

  const resolveExc = useMutation({
    mutationFn: ({ id, status }: { id: number; status: "resolved" | "dismissed" }) => resolveAutomationException(id, status),
    onSuccess: () => {
      invalidate();
      toast.info("Exception updated");
    },
  });

  const readAllNotifs = useMutation({
    mutationFn: markAllNotificationsRead,
    onSuccess: () => invalidate(),
  });

  const installSvc = useMutation({
    mutationFn: installWorkerService,
    onSuccess: (res) => {
      invalidate();
      toast.success("Background worker registered", res.message);
    },
    onError: (e) => toast.error("Registration failed", e instanceof Error ? e.message : String(e)),
  });

  const uninstallSvc = useMutation({
    mutationFn: uninstallWorkerService,
    onSuccess: (res) => {
      invalidate();
      toast.info("Background worker unregistered", res.message);
    },
    onError: (e) => toast.error("Unregister failed", e instanceof Error ? e.message : String(e)),
  });

  const recipes = recipesQ.data ?? [];
  const runs = runsQ.data ?? [];
  const exceptions = excQ.data ?? [];
  const notifications = notifQ.data ?? [];
  const unreadNotifs = notifications.filter((n) => !n.read).length;
  const worker = workerQ.data;
  const exportProfiles = exportProfilesQ.data ?? [];

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">Automation</h1>
          <p className="text-xs text-muted-foreground">
            Unattended end-to-end KPI pipelines · Runs even when the window is closed · Exceptions quarantined without blocking
          </p>
        </div>
        <Button size="sm" onClick={() => setShowWizard(true)}>
          <Sparkles className="h-3.5 w-3.5" />
          Setup Wizard
        </Button>
      </div>

      {showWizard && (
        <RecipeWizard
          onClose={() => setShowWizard(false)}
          onCompleted={() => {
            setShowWizard(false);
            invalidate();
          }}
        />
      )}

      {/* Worker Health Panel */}
      <Card data-testid="worker-health-card">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Cpu className="h-5 w-5 text-muted-foreground" />
            <div>
              <div className="flex items-center gap-2">
                <span className="text-sm font-semibold">Always-on Background Worker</span>
                <StatusPill tone={worker?.status === "running" ? "ok" : "neutral"}>
                  {worker?.status ?? "not_started"}
                </StatusPill>
                {worker?.os_service_installed && <StatusPill tone="ok">Login service registered</StatusPill>}
              </div>
              <p className="text-xs text-muted-foreground">
                {worker?.pid ? `PID ${worker.pid} · ` : ""}
                {worker?.scheduled_jobs.length ?? 0} scheduled job(s) · {worker?.disk_free_mb ?? 0} MB disk free
                {worker?.last_heartbeat_at ? ` · Last heartbeat: ${worker.last_heartbeat_at}` : ""}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {worker?.os_service_installed ? (
              <Button variant="outline" size="sm" onClick={() => uninstallSvc.mutate()} disabled={uninstallSvc.isPending}>
                Unregister login worker
              </Button>
            ) : (
              <Button variant="outline" size="sm" onClick={() => installSvc.mutate()} disabled={installSvc.isPending}>
                Register at login
              </Button>
            )}
          </div>
        </div>
      </Card>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-border pb-2 text-xs font-medium">
        <Button variant={tab === "recipes" ? "default" : "ghost"} size="sm" onClick={() => setTab("recipes")}>
          Recipes ({recipes.length})
        </Button>
        <Button variant={tab === "history" ? "default" : "ghost"} size="sm" onClick={() => setTab("history")}>
          Run History ({runs.length})
        </Button>
        <Button variant={tab === "exceptions" ? "default" : "ghost"} size="sm" onClick={() => setTab("exceptions")}>
          <AlertTriangle className="h-3.5 w-3.5" />
          Exceptions Inbox ({exceptions.length})
        </Button>
        <Button variant={tab === "notifications" ? "default" : "ghost"} size="sm" onClick={() => setTab("notifications")}>
          <Bell className="h-3.5 w-3.5" />
          Notifications ({unreadNotifs})
        </Button>
      </div>

      {/* Recipes Tab */}
      {tab === "recipes" && (
        <Card>
          <CardTitle>Automation recipes</CardTitle>
          {recipesQ.isError ? (
            <ErrorState title="Could not load recipes" message={recipesQ.error.message} onRetry={() => recipesQ.refetch()} />
          ) : recipesQ.isLoading ? (
            <LoadingState />
          ) : recipes.length === 0 ? (
            <EmptyState
              title="No automation recipes yet"
              description="Click Setup Wizard above to connect Gmail, pick your KPI sender/files, and confirm the auto-detected layout once."
            />
          ) : (
            <ul className="divide-y divide-border text-sm">
              {recipes.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{r.name}</span>
                      <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">v{r.version}</span>
                      {r.paused_reason ? (
                        <StatusPill tone="error">Paused: {r.paused_reason}</StatusPill>
                      ) : r.enabled ? (
                        <StatusPill tone="ok">Enabled</StatusPill>
                      ) : (
                        <StatusPill tone="neutral">Disabled</StatusPill>
                      )}
                    </div>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      Schedule: {String(r.triggers.schedule_kind ?? "daily")} at {String(r.triggers.time_hhmm ?? "08:00")} (
                      {String(r.triggers.timezone ?? "UTC")})
                      {r.last_run_at ? ` · Last run: ${r.last_run_at}` : " · Never run"}
                    </p>
                    <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs">
                      <span className="font-medium text-muted-foreground">Auto-export:</span>
                      {exportProfiles.length === 0 ? (
                        <Link to="/integrations" className="text-primary hover:underline">
                          Create a Looker Studio / export profile in Integrations →
                        </Link>
                      ) : (
                        <>
                          {exportProfiles.map((prof) => {
                            const linkedIds: number[] = Array.isArray(r.exports.profile_ids)
                              ? r.exports.profile_ids.map((x) => Number(x))
                              : [];
                            const checked = linkedIds.includes(prof.id);
                            return (
                              <label
                                key={prof.id}
                                className={`inline-flex cursor-pointer items-center gap-1.5 rounded border px-2 py-0.5 text-[11px] transition-colors ${
                                  checked
                                    ? "border-primary bg-primary/10 text-foreground"
                                    : "border-border bg-background text-muted-foreground hover:bg-muted/40"
                                }`}
                              >
                                <input
                                  type="checkbox"
                                  className="h-3 w-3 accent-[var(--primary)]"
                                  checked={checked}
                                  disabled={updateRecipeExports.isPending}
                                  onChange={(e) => {
                                    const next = e.target.checked
                                      ? [...linkedIds, prof.id]
                                      : linkedIds.filter((id) => id !== prof.id);
                                    updateRecipeExports.mutate({
                                      id: r.id,
                                      exportsCfg: r.exports,
                                      profileIds: next,
                                    });
                                  }}
                                />
                                <span>{prof.name}</span>
                                <span className="opacity-70">({prof.destination_id})</span>
                              </label>
                            );
                          })}
                          {Array.isArray(r.exports.profile_ids) && r.exports.profile_ids.length > 0 && (
                            <Link to="/integrations" className="ml-1 text-[11px] text-primary hover:underline">
                              Approve pending runs in Integrations →
                            </Link>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button
                      size="sm"
                      onClick={() => runMut.mutate({ id: r.id, dryRun: false })}
                      disabled={runMut.isPending}
                      aria-label={`Run now ${r.name}`}
                    >
                      <Play className="h-3.5 w-3.5" />
                      Run now
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => runMut.mutate({ id: r.id, dryRun: true })}
                      disabled={runMut.isPending}
                      aria-label={`Dry run ${r.name}`}
                    >
                      <FlaskConical className="h-3.5 w-3.5" />
                      Dry run
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => toggleRecipe.mutate({ id: r.id, enabled: !r.enabled })}
                    >
                      <Power className="h-3.5 w-3.5" />
                      {r.enabled ? "Disable" : "Enable"}
                    </Button>
                    <ConfirmDialog
                      trigger={
                        <Button variant="ghost" size="icon" aria-label={`Delete ${r.name}`}>
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      }
                      title="Delete this automation recipe?"
                      description="Stops future scheduled runs for this recipe. Past run history and generated reports stay intact."
                      confirmLabel="Delete"
                      onConfirm={() => removeRecipe.mutate(r.id)}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {/* History Tab */}
      {tab === "history" && (
        <div className="space-y-4">
          <Card>
            <CardTitle>Run history</CardTitle>
            {runs.length === 0 ? (
              <EmptyState title="No runs yet" description="Run a recipe manually or wait for its scheduled trigger." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-border text-muted-foreground">
                    <tr>
                      <th className="py-2 pr-3">Recipe</th>
                      <th className="py-2 pr-3">Trigger</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2 pr-3 text-right">Files</th>
                      <th className="py-2 pr-3 text-right">Records</th>
                      <th className="py-2 pr-3 text-right">Outputs</th>
                      <th className="py-2 text-right">Duration</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {runs.map((run) => (
                      <tr
                        key={run.id}
                        className="cursor-pointer hover:bg-muted/40"
                        onClick={() => setSelectedRun(run)}
                      >
                        <td className="py-2 pr-3 font-medium">
                          {run.recipe_name} <span className="font-mono text-muted-foreground">v{run.recipe_version}</span>
                        </td>
                        <td className="py-2 pr-3">{run.dry_run ? "dry run" : run.trigger_type}</td>
                        <td className="py-2 pr-3">
                          <StatusPill tone={runTone(run.status)}>{run.status.replace(/_/g, " ")}</StatusPill>
                        </td>
                        <td className="py-2 pr-3 text-right tabular-nums">
                          {run.files_processed} ok / {run.files_quarantined} q / {run.files_failed} fail
                        </td>
                        <td className="py-2 pr-3 text-right tabular-nums">{run.records_computed}</td>
                        <td className="py-2 pr-3 text-right tabular-nums">{run.outputs.length}</td>
                        <td className="py-2 text-right tabular-nums">{run.duration_ms} ms</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {selectedRun && (
            <Card data-testid="run-detail-card">
              <CardTitle>
                Run #{selectedRun.id} — {selectedRun.recipe_name} (v{selectedRun.recipe_version})
              </CardTitle>
              <div className="mb-3 flex flex-wrap gap-2">
                {Object.entries(selectedRun.stages).map(([stage, info]) => (
                  <div key={stage} className="rounded border border-border px-2.5 py-1 text-xs">
                    <span className="font-medium capitalize">{stage}:</span>{" "}
                    <span className="text-muted-foreground">{String((info as { status?: string }).status ?? "pending")}</span>
                  </div>
                ))}
              </div>
              {selectedRun.logs.length > 0 && (
                <pre className="max-h-48 overflow-auto rounded bg-muted/40 p-2.5 text-[11px]">
                  {selectedRun.logs.join("\n")}
                </pre>
              )}
            </Card>
          )}
        </div>
      )}

      {/* Exceptions Inbox Tab */}
      {tab === "exceptions" && (
        <Card data-testid="exceptions-inbox">
          <CardTitle>Exceptions inbox</CardTitle>
          {exceptions.length === 0 ? (
            <EmptyState title="No open exceptions" description="All automated files processed cleanly." />
          ) : (
            <ul className="divide-y divide-border text-xs">
              {exceptions.map((e) => (
                <li key={e.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <StatusPill tone={e.severity === "error" ? "error" : "warn"}>{e.kind.replace(/_/g, " ")}</StatusPill>
                      <span className="font-medium">{e.title}</span>
                    </div>
                    <p className="mt-0.5 text-muted-foreground">{e.reason}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    {e.action_hint === "review_mapping" && (
                      <Link to="/processing">
                        <Button size="sm" variant="outline">
                          Review mapping
                        </Button>
                      </Link>
                    )}
                    {e.action_hint === "reconnect_gmail" && (
                      <Link to="/email">
                        <Button size="sm" variant="outline">
                          Reconnect Gmail
                        </Button>
                      </Link>
                    )}
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => resolveExc.mutate({ id: e.id, status: "dismissed" })}
                    >
                      Dismiss
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {/* Notifications Tab */}
      {tab === "notifications" && (
        <Card>
          <div className="mb-3 flex items-center justify-between">
            <CardTitle>Notifications</CardTitle>
            {unreadNotifs > 0 && (
              <Button size="sm" variant="ghost" onClick={() => readAllNotifs.mutate()}>
                <CheckCheck className="h-3.5 w-3.5" />
                Mark all read
              </Button>
            )}
          </div>
          {notifications.length === 0 ? (
            <EmptyState title="No notifications yet" description="Run summaries, quarantine notices, and staleness alerts appear here." />
          ) : (
            <ul className="divide-y divide-border text-xs">
              {notifications.map((n) => (
                <li key={n.id} className="flex items-center justify-between gap-3 py-2.5">
                  <div>
                    <div className="flex items-center gap-2">
                      <StatusPill tone={n.severity === "error" ? "error" : n.severity === "warning" ? "warn" : "ok"}>
                        {n.kind}
                      </StatusPill>
                      <span className={n.read ? "text-muted-foreground" : "font-semibold"}>{n.title}</span>
                    </div>
                    <p className="mt-0.5 text-muted-foreground">{n.message}</p>
                  </div>
                  {n.action_route && (
                    <Link to={n.action_route}>
                      <Button size="sm" variant="outline">
                        Open
                      </Button>
                    </Link>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
    </div>
  );
}
