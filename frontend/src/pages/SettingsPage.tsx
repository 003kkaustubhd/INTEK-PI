import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { Download, FolderOpen, RefreshCw, RotateCcw, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { ErrorState, LoadingState } from "@/components/common/States";
import { UpdateModal } from "@/components/layout/UpdateBanner";
import { useAppSettings, useHealth } from "@/hooks/useBackend";
import {
  checkForUpdates,
  deleteAllLogs,
  deleteAllProcessed,
  deleteAllReports,
  deleteEverything,
  deleteProcessedForFile,
  fetchDiagnosticBundle,
  fetchStorageInventory,
  updateSettings,
  type UpdateCheck,
} from "@/services/api";
import { toast } from "@/stores/toastStore";
import { useThemeStore, type ThemeMode } from "@/stores/themeStore";

const THEMES: { value: ThemeMode; label: string }[] = [
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
  { value: "system", label: "System" },
];

function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

export function SettingsPage() {
  const settings = useAppSettings();
  const health = useHealth();
  const storage = useQuery({ queryKey: ["privacy-storage"], queryFn: fetchStorageInventory });
  const qc = useQueryClient();
  const { mode, setMode } = useThemeStore();
  const [reportsDirDraft, setReportsDirDraft] = useState("");
  const [exportingDiag, setExportingDiag] = useState(false);
  const [availableUpdate, setAvailableUpdate] = useState<UpdateCheck | null>(null);

  const checkUpdateMut = useMutation({
    mutationFn: checkForUpdates,
    onSuccess: (res) => {
      if (res.update_available) {
        setAvailableUpdate(res);
      } else {
        toast.success("You're up to date", `INTEK-PI v${res.current_version} is the latest release.`);
      }
    },
    onError: (e) => toast.error("Could not check for updates", e instanceof Error ? e.message : String(e)),
  });

  async function handleExportDiagnostics() {
    setExportingDiag(true);
    try {
      const bundle = await fetchDiagnosticBundle();
      const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `intek-pi-diagnostics-v${health.data?.version ?? "0.1.0"}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success("Diagnostic logs exported", "Employee names, emails, paths, and tokens were stripped.");
    } catch (e) {
      toast.error("Could not export diagnostics", e instanceof Error ? e.message : String(e));
    } finally {
      setExportingDiag(false);
    }
  }

  useEffect(() => {
    if (settings.data) {
      setReportsDirDraft(settings.data.reports_output_dir ?? "");
    }
  }, [settings.data]);

  async function pickReportsFolder() {
    try {
      const picked = await openDialog({
        directory: true,
        multiple: false,
        title: "Choose folder for generated INTEK-PI reports",
      });
      if (typeof picked === "string" && picked.trim()) {
        setReportsDirDraft(picked);
        save.mutate({ reports_output_dir: picked });
      }
    } catch (e) {
      toast.error("Could not open folder picker", e instanceof Error ? e.message : String(e));
    }
  }

  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ["privacy-storage"] });
    qc.invalidateQueries({ queryKey: ["overview"] });
    qc.invalidateQueries({ queryKey: ["imports"] });
    qc.invalidateQueries({ queryKey: ["reports"] });
    qc.invalidateQueries({ queryKey: ["kpi-records"] });
    qc.invalidateQueries({ queryKey: ["automation-runs"] });
    qc.invalidateQueries({ queryKey: ["export-audit"] });
  };

  const save = useMutation({
    mutationFn: updateSettings,
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      qc.invalidateQueries({ queryKey: ["overview"] });
      qc.invalidateQueries({ queryKey: ["privacy-storage"] });
      toast.success("Settings saved");
    },
    onError: (e) => toast.error("Could not save settings", e instanceof Error ? e.message : String(e)),
  });

  const delFileMut = useMutation({
    mutationFn: deleteProcessedForFile,
    onSuccess: (res) => {
      invalidateAll();
      toast.success("Processed dataset deleted", `Removed ${res.kpi_records_deleted} KPI record(s).`);
    },
    onError: (e) => toast.error("Delete failed", e instanceof Error ? e.message : String(e)),
  });

  const delProcessedMut = useMutation({
    mutationFn: deleteAllProcessed,
    onSuccess: (res) => {
      invalidateAll();
      toast.success("Processed data deleted", `Removed ${res.kpi_records_deleted} KPI record(s).`);
    },
    onError: (e) => toast.error("Delete failed", e instanceof Error ? e.message : String(e)),
  });

  const delReportsMut = useMutation({
    mutationFn: deleteAllReports,
    onSuccess: (res) => {
      invalidateAll();
      toast.success("Reports deleted", `Removed ${res.files_removed} report item(s).`);
    },
    onError: (e) => toast.error("Delete failed", e instanceof Error ? e.message : String(e)),
  });

  const delLogsMut = useMutation({
    mutationFn: deleteAllLogs,
    onSuccess: () => {
      invalidateAll();
      toast.success("Logs cleared");
    },
    onError: (e) => toast.error("Clear failed", e instanceof Error ? e.message : String(e)),
  });

  const delEverythingMut = useMutation({
    mutationFn: deleteEverything,
    onSuccess: () => {
      invalidateAll();
      toast.success("All app data deleted", "Local database, reports, logs, and stored credentials were cleared.");
    },
    onError: (e) => toast.error("Delete everything failed", e instanceof Error ? e.message : String(e)),
  });

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <Card>
        <CardTitle>Appearance</CardTitle>
        <div role="radiogroup" aria-label="Theme" className="flex gap-2">
          {THEMES.map((t) => (
            <Button
              key={t.value}
              role="radio"
              aria-checked={mode === t.value}
              variant={mode === t.value ? "default" : "outline"}
              size="sm"
              onClick={() => setMode(t.value)}
            >
              {t.label}
            </Button>
          ))}
        </div>
      </Card>

      <Card>
        <CardTitle>Privacy &amp; Offline Mode</CardTitle>
        {settings.isError ? (
          <ErrorState title="Could not load settings" message={String(settings.error)} onRetry={() => settings.refetch()} />
        ) : !settings.data ? (
          <LoadingState />
        ) : (
          <div className="space-y-4">
            <label className="flex cursor-pointer items-start gap-3">
              <input
                type="checkbox"
                className="mt-1 h-4 w-4 accent-[var(--primary)]"
                checked={settings.data.offline_mode}
                disabled={save.isPending}
                onChange={(e) => save.mutate({ offline_mode: e.target.checked })}
              />
              <span>
                <span className="block text-sm font-medium">Offline mode</span>
                <span className="block text-sm text-muted-foreground">
                  Blocks all internet traffic from the app. Gmail import and cloud exports stay disabled while this is on,
                  including scheduled automation runs.
                </span>
              </span>
            </label>

            <div className="border-t border-border pt-4">
              <label className="flex cursor-pointer items-start gap-3">
                <input
                  type="checkbox"
                  className="mt-1 h-4 w-4 accent-[var(--primary)]"
                  checked={settings.data.no_retention_mode}
                  disabled={save.isPending}
                  onChange={(e) => save.mutate({ no_retention_mode: e.target.checked })}
                />
                <span>
                  <span className="block text-sm font-medium">No-retention mode</span>
                  <span className="block text-sm text-muted-foreground">
                    Process files in memory and write only generated reports. No cleaned KPI datasets, cleaning logs,
                    data-quality rows, or extracted sample rows are kept in the local database.
                  </span>
                </span>
              </label>

              {settings.data.no_retention_mode && (
                <div className="mt-3 ml-7 space-y-2.5 rounded-md border border-border bg-muted/40 p-3">
                  <div className="text-xs font-medium text-muted-foreground">
                    Optional metadata kept during no-retention runs (turn off for zero metadata):
                  </div>
                  <label className="flex cursor-pointer items-start gap-2.5">
                    <input
                      type="checkbox"
                      className="mt-0.5 h-4 w-4 accent-[var(--primary)]"
                      checked={settings.data.record_file_hashes}
                      disabled={save.isPending}
                      onChange={(e) => save.mutate({ record_file_hashes: e.target.checked })}
                    />
                    <span className="text-xs">
                      <span className="font-medium">Record file hashes</span> — keeps SHA-256 hashes for duplicate detection.
                    </span>
                  </label>
                  <label className="flex cursor-pointer items-start gap-2.5">
                    <input
                      type="checkbox"
                      className="mt-0.5 h-4 w-4 accent-[var(--primary)]"
                      checked={settings.data.record_job_history}
                      disabled={save.isPending}
                      onChange={(e) => save.mutate({ record_job_history: e.target.checked })}
                    />
                    <span className="text-xs">
                      <span className="font-medium">Record job history</span> — keeps automation run summaries and report history entries.
                    </span>
                  </label>
                </div>
              )}
            </div>
          </div>
        )}
      </Card>

      <Card>
        <div className="mb-3 flex items-center justify-between gap-2">
          <h2 className="text-sm font-medium text-muted-foreground">Storage &amp; Data Retention</h2>
          {storage.data?.permissions_hardened && (
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-700 dark:text-emerald-400">
              <ShieldCheck className="h-3.5 w-3.5" />
              User-only folder permissions
            </span>
          )}
        </div>
        {storage.isError ? (
          <ErrorState title="Could not load storage info" message={String(storage.error)} onRetry={() => storage.refetch()} />
        ) : !storage.data ? (
          <LoadingState />
        ) : (
          <div className="space-y-4">
            <p className="text-xs text-muted-foreground">
              INTEK-PI references your original files in place and stores only derived data inside the app-data folder below.
              Generated reports default to <span className="font-mono">Desktop\INTEK-PI Reports</span>, or any folder you choose.
              Deleting data here never modifies or deletes your original source files.
            </p>

            <div className="space-y-2 rounded-md border border-border bg-muted/20 p-3 text-xs">
              <div className="font-medium">Reports save location</div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  aria-label="Reports output folder"
                  value={reportsDirDraft}
                  onChange={(e) => setReportsDirDraft(e.target.value)}
                  placeholder="Default: Desktop\INTEK-PI Reports"
                  className="h-8 min-w-[240px] flex-1 rounded border border-border bg-background px-2 font-mono text-xs"
                />
                <Button type="button" variant="outline" size="sm" onClick={() => void pickReportsFolder()}>
                  <FolderOpen className="h-3.5 w-3.5" />
                  Browse
                </Button>
                <Button
                  type="button"
                  size="sm"
                  disabled={save.isPending || reportsDirDraft.trim() === (settings.data?.reports_output_dir ?? "")}
                  onClick={() => save.mutate({ reports_output_dir: reportsDirDraft.trim() })}
                >
                  Save path
                </Button>
                {settings.data?.reports_output_dir && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={save.isPending}
                    onClick={() => {
                      setReportsDirDraft("");
                      save.mutate({ reports_output_dir: "" });
                    }}
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    Reset to Desktop
                  </Button>
                )}
              </div>
              <div className="text-[11px] text-muted-foreground">
                Active folder: <span className="font-mono">{storage.data.reports_dir}</span>
              </div>
            </div>

            <div className="divide-y divide-border rounded-md border border-border text-xs">
              <div className="flex items-center justify-between gap-3 px-3 py-2">
                <div className="min-w-0">
                  <div className="font-medium">Local database (SQLite WAL)</div>
                  <div className="truncate font-mono text-[11px] text-muted-foreground">{storage.data.db_path}</div>
                </div>
                <div className="shrink-0 text-right tabular-nums">
                  <div className="font-medium">{fmtBytes(storage.data.db_size_bytes)}</div>
                  <div className="text-muted-foreground">{storage.data.counts.kpi_records ?? 0} KPI rows</div>
                </div>
              </div>
              <div className="flex items-center justify-between gap-3 px-3 py-2">
                <div className="min-w-0">
                  <div className="font-medium">Generated reports</div>
                  <div className="truncate font-mono text-[11px] text-muted-foreground">{storage.data.reports_dir}</div>
                </div>
                <div className="shrink-0 text-right tabular-nums">
                  <div className="font-medium">{fmtBytes(storage.data.reports_size_bytes)}</div>
                  <div className="text-muted-foreground">{storage.data.reports_file_count} file(s)</div>
                </div>
              </div>
              <div className="flex items-center justify-between gap-3 px-3 py-2">
                <div className="min-w-0">
                  <div className="font-medium">Application logs</div>
                  <div className="truncate font-mono text-[11px] text-muted-foreground">{storage.data.logs_dir}</div>
                </div>
                <div className="shrink-0 text-right tabular-nums">
                  <div className="font-medium">{fmtBytes(storage.data.logs_size_bytes)}</div>
                </div>
              </div>
              <div className="flex items-center justify-between gap-3 px-3 py-2">
                <div className="min-w-0">
                  <div className="font-medium">Downloaded Gmail attachments</div>
                  <div className="truncate font-mono text-[11px] text-muted-foreground">{storage.data.attachments_dir}</div>
                </div>
                <div className="shrink-0 text-right tabular-nums">
                  <div className="font-medium">{fmtBytes(storage.data.attachments_size_bytes)}</div>
                  <div className="text-muted-foreground">{storage.data.attachments_file_count} file(s)</div>
                </div>
              </div>
            </div>

            {storage.data.processed_files.length > 0 && (
              <div className="space-y-1.5">
                <div className="text-xs font-medium text-muted-foreground">Processed datasets by file</div>
                <div className="divide-y divide-border rounded-md border border-border text-xs">
                  {storage.data.processed_files.map((pf) => (
                    <div key={pf.import_id} className="flex items-center justify-between gap-2 px-3 py-1.5">
                      <div className="min-w-0 truncate">
                        <span className="font-medium">{pf.source_file}</span>
                        <span className="ml-2 text-muted-foreground">({pf.records} records)</span>
                      </div>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={delFileMut.isPending}
                        onClick={() => delFileMut.mutate(pf.import_id)}
                      >
                        <Trash2 className="mr-1 h-3.5 w-3.5" />
                        Delete
                      </Button>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="flex flex-wrap gap-2 pt-1">
              <ConfirmDialog
                trigger={<Button variant="outline" size="sm">Delete processed data</Button>}
                title="Delete all processed datasets?"
                description="Removes all cleaned KPI records, cleaning logs, data-quality issues, and mapping reviews from the local database. Generated report files and original source files are kept."
                confirmLabel="Delete processed data"
                onConfirm={() => delProcessedMut.mutate()}
              />
              <ConfirmDialog
                trigger={<Button variant="outline" size="sm">Delete reports</Button>}
                title="Delete all generated reports?"
                description="Deletes all Excel, CSV, PDF, and HTML report files from INTEK-PI's reports folder and clears report history."
                confirmLabel="Delete reports"
                onConfirm={() => delReportsMut.mutate()}
              />
              <ConfirmDialog
                trigger={<Button variant="outline" size="sm">Clear logs</Button>}
                title="Clear application logs?"
                description="Truncates rotating log files and clears activity log entries."
                confirmLabel="Clear logs"
                onConfirm={() => delLogsMut.mutate()}
              />
              <ConfirmDialog
                trigger={<Button variant="destructive" size="sm">Delete everything</Button>}
                title="Delete everything in INTEK-PI?"
                description="Permanently deletes all local database records, generated reports, downloaded Gmail attachments, local BI exports, logs, and stored OAuth credentials from the OS credential manager. Your original source files outside INTEK-PI are never touched."
                confirmLabel="Delete everything"
                onConfirm={() => delEverythingMut.mutate()}
              />
            </div>
          </div>
        )}
      </Card>

      <Card>
        <CardTitle>Column mapping</CardTitle>
        {settings.isError ? (
          <ErrorState title="Could not load settings" message={String(settings.error)} onRetry={() => settings.refetch()} />
        ) : !settings.data ? (
          <LoadingState />
        ) : (
          <div className="space-y-4">
            <label className="flex cursor-pointer items-start gap-3">
              <input
                type="checkbox"
                className="mt-1 h-4 w-4 accent-[var(--primary)]"
                checked={settings.data.auto_accept_mappings}
                disabled={save.isPending}
                onChange={(e) => save.mutate({ auto_accept_mappings: e.target.checked })}
              />
              <span>
                <span className="block text-sm font-medium">Auto-accept high-confidence column mappings</span>
                <span className="block text-sm text-muted-foreground">
                  Off by default. When off, every new file layout is held for one-time review before its profile is saved.
                </span>
              </span>
            </label>
            <label className="flex items-center justify-between gap-4 text-sm">
              <span className="text-muted-foreground">Auto-accept confidence threshold (0.50 – 1.00)</span>
              <input
                type="number"
                min={0.5}
                max={1.0}
                step={0.05}
                value={settings.data.mapping_confidence_threshold}
                disabled={save.isPending}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  if (!Number.isNaN(v) && v >= 0.5 && v <= 1.0) save.mutate({ mapping_confidence_threshold: v });
                }}
                className="h-8 w-24 rounded-md border border-border bg-background px-2 text-right tabular-nums"
              />
            </label>
          </div>
        )}
      </Card>

      <Card>
        <CardTitle>Support &amp; Updates</CardTitle>
        <div className="space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="font-medium text-foreground">
                INTEK-PI v{health.data?.version ?? "1.1.1"}
                {health.data?.database ? ` · Schema v${health.data.database.schema_version}` : ""}
              </div>
              <div className="text-muted-foreground">
                In-app SHA-256-verified updates (never installs silently; always blocked in Offline mode).
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={Boolean(settings.data?.offline_mode) || checkUpdateMut.isPending}
                onClick={() => checkUpdateMut.mutate()}
              >
                <RefreshCw className={`h-3.5 w-3.5 ${checkUpdateMut.isPending ? "animate-spin" : ""}`} />
                {checkUpdateMut.isPending ? "Checking…" : "Check for updates"}
              </Button>
              <Button variant="outline" size="sm" disabled={exportingDiag} onClick={() => void handleExportDiagnostics()}>
                <Download className="h-3.5 w-3.5" />
                Export diagnostic logs
              </Button>
            </div>
          </div>

          {settings.data && (
            <label className="flex cursor-pointer items-start gap-2.5 border-t border-border pt-3">
              <input
                type="checkbox"
                className="mt-0.5 h-4 w-4 accent-[var(--primary)]"
                checked={settings.data.check_updates_on_launch}
                disabled={save.isPending}
                onChange={(e) => save.mutate({ check_updates_on_launch: e.target.checked })}
              />
              <span>
                <span className="block font-medium text-foreground">Check for new releases on launch</span>
                <span className="block text-muted-foreground">
                  Shows an in-app notification banner when a newer release is available. Automatically skipped when Offline mode is ON.
                </span>
              </span>
            </label>
          )}

          <p className="text-[11px] text-muted-foreground">
            Diagnostic bundles automatically strip employee names, email addresses, OS usernames in paths, and API tokens.
          </p>
        </div>
      </Card>

      {availableUpdate && <UpdateModal update={availableUpdate} onClose={() => setAvailableUpdate(null)} />}

      <Card>
        <CardTitle>Interface preferences</CardTitle>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            onClick={() => save.mutate({ onboarding_completed: false })}
            disabled={save.isPending}
          >
            Run welcome setup again
          </Button>
          <ConfirmDialog
            trigger={<Button variant="outline">Reset interface preferences</Button>}
            title="Reset interface preferences?"
            description="This resets the theme to follow your system. Your data and app settings are not affected."
            confirmLabel="Reset"
            onConfirm={() => {
              setMode("system");
              toast.success("Interface preferences reset");
            }}
          />
        </div>
      </Card>
    </div>
  );
}
