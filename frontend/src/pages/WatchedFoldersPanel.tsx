import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { open } from "@tauri-apps/plugin-dialog";
import { Eye, EyeOff, FolderPlus, Play, Power, RefreshCw, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { EmptyState, ErrorState, LoadingState, StatusPill } from "@/components/common/States";
import { useBackendReady } from "@/hooks/useBackend";
import {
  createWatchedFolder,
  deleteWatchedFolder,
  fetchWatchedFiles,
  fetchWatchedFolders,
  processPendingWatchedFiles,
  processWatchedFile,
  rescanAllWatchedFolders,
  rescanWatchedFolder,
  setWatchedFileIgnored,
  updateWatchedFolder,
} from "@/services/api";
import { isTauri } from "@/services/backend";
import { toast } from "@/stores/toastStore";

function splitList(raw: string): string[] {
  return raw
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function fileStatusTone(status: string): "ok" | "warn" | "error" | "neutral" {
  if (status === "processed") return "ok";
  if (status === "failed" || status === "too_large" || status === "missing") return "error";
  if (status === "new" || status === "updated" || status === "needs_review" || status === "locked") return "warn";
  return "neutral";
}

function folderStatusTone(status: string): "ok" | "warn" | "error" | "neutral" {
  if (status === "active") return "ok";
  if (status === "missing") return "error";
  return "neutral";
}

export function WatchedFoldersPanel() {
  const { ready } = useBackendReady();
  const qc = useQueryClient();

  const [folderPath, setFolderPath] = useState("");
  const [recursive, setRecursive] = useState(true);
  const [copyToStorage, setCopyToStorage] = useState(false);
  const [watchNewOnly, setWatchNewOnly] = useState(false);
  const [includePatterns, setIncludePatterns] = useState("");
  const [excludePatterns, setExcludePatterns] = useState("~$*, *.tmp, *.part, *.crdownload");
  const [statusFilter, setStatusFilter] = useState("");

  const foldersQuery = useQuery({
    queryKey: ["watched-folders"],
    queryFn: fetchWatchedFolders,
    enabled: ready,
    retry: false,
  });

  const filesQuery = useQuery({
    queryKey: ["watched-files", statusFilter],
    queryFn: () => fetchWatchedFiles(statusFilter ? { status: statusFilter } : undefined),
    enabled: ready,
    retry: false,
  });

  const invalidateAll = () => {
    void qc.invalidateQueries({ queryKey: ["watched-folders"] });
    void qc.invalidateQueries({ queryKey: ["watched-files"] });
    void qc.invalidateQueries({ queryKey: ["imports"] });
    void qc.invalidateQueries({ queryKey: ["overview"] });
  };

  const addFolder = useMutation({
    mutationFn: createWatchedFolder,
    onSuccess: (f) => {
      setFolderPath("");
      invalidateAll();
      toast.success("Watched folder added", `${f.label} (${f.total_files} file(s) detected)`);
    },
    onError: (e) => toast.error("Could not add watched folder", e instanceof Error ? e.message : String(e)),
  });

  const toggleFolder = useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) => updateWatchedFolder(id, { enabled }),
    onSuccess: (f) => {
      invalidateAll();
      toast.info(f.enabled ? "Folder watching enabled" : "Folder watching paused", f.label);
    },
    onError: (e) => toast.error("Update failed", e instanceof Error ? e.message : String(e)),
  });

  const removeFolder = useMutation({
    mutationFn: deleteWatchedFolder,
    onSuccess: () => {
      invalidateAll();
      toast.success("Watched folder removed", "Your folder and files on disk were not touched.");
    },
    onError: (e) => toast.error("Could not remove folder", e instanceof Error ? e.message : String(e)),
  });

  const rescanAll = useMutation({
    mutationFn: rescanAllWatchedFolders,
    onSuccess: (res) => {
      invalidateAll();
      toast.info("Rescan complete", `Scanned ${res.folders_scanned} watched folder(s).`);
    },
    onError: (e) => toast.error("Rescan failed", e instanceof Error ? e.message : String(e)),
  });

  const rescanOne = useMutation({
    mutationFn: rescanWatchedFolder,
    onSuccess: () => {
      invalidateAll();
      toast.info("Folder rescanned");
    },
    onError: (e) => toast.error("Rescan failed", e instanceof Error ? e.message : String(e)),
  });

  const processOne = useMutation({
    mutationFn: processWatchedFile,
    onSuccess: (res) => {
      invalidateAll();
      if (res.status === "failed") {
        toast.error(`Failed: ${res.file.display_name}`, res.file.error_message ?? undefined);
      } else if (res.status === "duplicate") {
        toast.info(`Duplicate skipped: ${res.file.display_name}`);
      } else {
        toast.success(`Processed ${res.file.display_name}`, `Status: ${res.status}`);
      }
    },
    onError: (e) => toast.error("Processing failed", e instanceof Error ? e.message : String(e)),
  });

  const processPending = useMutation({
    mutationFn: processPendingWatchedFiles,
    onSuccess: (res) => {
      invalidateAll();
      toast.success(
        "Pending files processed",
        `${res.processed} processed · ${res.duplicate} duplicate · ${res.needs_review} needs review · ${res.failed} failed`,
      );
    },
    onError: (e) => toast.error("Batch processing failed", e instanceof Error ? e.message : String(e)),
  });

  const toggleIgnore = useMutation({
    mutationFn: ({ id, ignored }: { id: number; ignored: boolean }) => setWatchedFileIgnored(id, ignored),
    onSuccess: (f) => {
      invalidateAll();
      toast.info(f.ignored ? `Ignored ${f.display_name}` : `Unignored ${f.display_name}`);
    },
    onError: (e) => toast.error("Action failed", e instanceof Error ? e.message : String(e)),
  });

  async function browseFolder() {
    if (!isTauri()) return;
    try {
      const picked = await open({ directory: true, multiple: false });
      if (typeof picked === "string" && picked.trim()) {
        setFolderPath(picked);
      }
    } catch (e) {
      toast.error("Could not open folder picker", e instanceof Error ? e.message : String(e));
    }
  }

  function onAddSubmit(e: FormEvent) {
    e.preventDefault();
    const cleaned = folderPath.trim().replace(/^"(.*)"$/, "$1");
    if (!cleaned) return;
    addFolder.mutate({
      path: cleaned,
      recursive,
      include_patterns: splitList(includePatterns),
      exclude_patterns: splitList(excludePatterns),
      copy_to_storage: copyToStorage,
      watch_new_only: watchNewOnly,
    });
  }

  const folders = foldersQuery.data ?? [];
  const files = filesQuery.data ?? [];
  const hasPending = files.some((f) => f.status === "new" || f.status === "updated");

  return (
    <div className="space-y-6" data-testid="watched-folders-section">
      {/* Watched Folders Management */}
      <Card>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle>Watched folders</CardTitle>
            <p className="text-xs text-muted-foreground">
              Automatically detect new or updated KPI files locally (no internet). Originals stay in place and are never altered.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => rescanAll.mutate()}
              disabled={rescanAll.isPending || folders.length === 0}
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Rescan all
            </Button>
            <Button
              type="button"
              size="sm"
              onClick={() => processPending.mutate()}
              disabled={processPending.isPending || !hasPending}
            >
              <Play className="h-3.5 w-3.5" />
              Process pending
            </Button>
          </div>
        </div>

        <form onSubmit={onAddSubmit} className="space-y-3 rounded-md border border-border bg-muted/20 p-3">
          <div className="flex flex-wrap gap-2">
            <input
              aria-label="Watched folder path"
              value={folderPath}
              onChange={(e) => setFolderPath(e.target.value)}
              placeholder="C:\Reports\KPI_Dropzone"
              className="h-9 min-w-[220px] flex-1 rounded-md border border-border bg-background px-3 text-sm"
            />
            <Button type="button" variant="outline" onClick={() => void browseFolder()} disabled={!isTauri()}>
              <FolderPlus className="h-4 w-4" />
              Browse folder
            </Button>
            <Button type="submit" disabled={!folderPath.trim() || addFolder.isPending}>
              {addFolder.isPending ? "Adding…" : "Add folder"}
            </Button>
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <label className="text-xs">
              <span className="text-muted-foreground">Include filename patterns (optional, comma-separated)</span>
              <input
                aria-label="Include filename patterns"
                value={includePatterns}
                onChange={(e) => setIncludePatterns(e.target.value)}
                placeholder="kpi_*.csv, *monthly*.xlsx"
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
              />
            </label>
            <label className="text-xs">
              <span className="text-muted-foreground">Exclude patterns (comma-separated)</span>
              <input
                aria-label="Exclude patterns"
                value={excludePatterns}
                onChange={(e) => setExcludePatterns(e.target.value)}
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
              />
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-4 text-xs">
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={recursive}
                onChange={(e) => setRecursive(e.target.checked)}
              />
              Watch subfolders (recursive)
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={watchNewOnly}
                onChange={(e) => setWatchNewOnly(e.target.checked)}
              />
              Watch new files only (ignore older files already in folder)
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={copyToStorage}
                onChange={(e) => setCopyToStorage(e.target.checked)}
              />
              Copy into app storage (off by default — originals stay in place)
            </label>
          </div>
        </form>

        <div className="mt-4">
          {foldersQuery.isError ? (
            <ErrorState title="Could not load watched folders" message={foldersQuery.error.message} onRetry={() => foldersQuery.refetch()} />
          ) : foldersQuery.isLoading ? (
            <LoadingState label="Loading watched folders…" />
          ) : folders.length === 0 ? (
            <EmptyState
              title="No watched folders configured"
              description="Add a local folder above to automatically detect incoming KPI files."
            />
          ) : (
            <ul className="divide-y divide-border text-sm">
              {folders.map((f) => (
                <li key={f.id} className="flex flex-wrap items-center gap-3 py-2.5">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-medium">{f.label}</span>
                      <StatusPill tone={folderStatusTone(f.status)}>{f.status}</StatusPill>
                      <span className="text-xs text-muted-foreground">
                        {f.recursive ? "Recursive" : "Top-level"} · {f.copy_to_storage ? "Copy to storage" : "In-place"}
                      </span>
                    </div>
                    <p className="truncate text-xs text-muted-foreground">{f.path}</p>
                    <p className="text-xs text-muted-foreground">
                      {f.total_files} seen · {f.pending_files} pending · {f.processed_files} processed
                      {f.last_error ? ` · ${f.last_error}` : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-1">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => toggleFolder.mutate({ id: f.id, enabled: !f.enabled })}
                      aria-label={f.enabled ? `Disable ${f.label}` : `Enable ${f.label}`}
                    >
                      <Power className="h-3.5 w-3.5" />
                      {f.enabled ? "Disable" : "Enable"}
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => rescanOne.mutate(f.id)}
                      aria-label={`Rescan ${f.label}`}
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                      Rescan
                    </Button>
                    <ConfirmDialog
                      trigger={
                        <Button variant="ghost" size="icon" aria-label={`Remove watched folder ${f.label}`}>
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      }
                      title="Remove this watched folder?"
                      description="Stops monitoring this folder and clears its detection history. Your folder and original files are never touched."
                      confirmLabel="Remove"
                      onConfirm={() => removeFolder.mutate(f.id)}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </Card>

      {/* Detection & Processing History */}
      <Card>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle>Watched-folder detections &amp; history</CardTitle>
            <p className="text-xs text-muted-foreground">
              Stable files detected in watched folders. Duplicates are skipped automatically; changed files wait for your approval.
            </p>
          </div>
          <select
            aria-label="Filter detection status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="h-8 rounded-md border border-border bg-background px-2 text-xs text-foreground"
          >
            <option value="">All statuses</option>
            <option value="new">New</option>
            <option value="updated">Updated</option>
            <option value="processed">Processed</option>
            <option value="duplicate">Duplicate</option>
            <option value="needs_review">Needs review</option>
            <option value="failed">Failed</option>
            <option value="locked">Locked</option>
            <option value="too_large">Too large</option>
            <option value="ignored">Ignored</option>
            <option value="missing">Missing</option>
          </select>
        </div>

        {filesQuery.isError ? (
          <ErrorState title="Could not load detection history" message={filesQuery.error.message} onRetry={() => filesQuery.refetch()} />
        ) : filesQuery.isLoading ? (
          <LoadingState label="Loading detection history…" />
        ) : files.length === 0 ? (
          <EmptyState
            title="No watched-folder detections yet"
            description="Drop a supported KPI file into an enabled watched folder or click Rescan."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border text-muted-foreground">
                <tr>
                  <th className="py-2 pr-3">File</th>
                  <th className="py-2 pr-3">Size</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2 pr-3">Notes / Error</th>
                  <th className="py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {files.map((wf) => (
                  <tr key={wf.id}>
                    <td className="py-2 pr-3">
                      <span className="block font-medium">{wf.display_name}</span>
                      <span className="block max-w-xs truncate text-[11px] text-muted-foreground">{wf.path}</span>
                    </td>
                    <td className="py-2 pr-3 tabular-nums">{formatBytes(wf.size_bytes)}</td>
                    <td className="py-2 pr-3">
                      <StatusPill tone={fileStatusTone(wf.status)}>{wf.status.replace("_", " ")}</StatusPill>
                    </td>
                    <td className="py-2 pr-3 text-muted-foreground">{wf.error_message ?? "—"}</td>
                    <td className="py-2 text-right">
                      <div className="inline-flex items-center gap-1">
                        {!wf.ignored && (wf.status === "new" || wf.status === "updated" || wf.status === "failed") && (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => processOne.mutate(wf.id)}
                            disabled={processOne.isPending}
                            aria-label={`Process ${wf.display_name}`}
                          >
                            <Play className="h-3 w-3" />
                            {wf.status === "updated" ? "Reprocess" : "Process"}
                          </Button>
                        )}
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => toggleIgnore.mutate({ id: wf.id, ignored: !wf.ignored })}
                          aria-label={wf.ignored ? `Unignore ${wf.display_name}` : `Ignore ${wf.display_name}`}
                        >
                          {wf.ignored ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
                          {wf.ignored ? "Unignore" : "Ignore"}
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
