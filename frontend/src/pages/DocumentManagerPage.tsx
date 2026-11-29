import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { open } from "@tauri-apps/plugin-dialog";
import { FileUp, FolderOpen, Trash2 } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { EmptyState, ErrorState, LoadingState, StatusPill } from "@/components/common/States";
import { useBackendReady } from "@/hooks/useBackend";
import { deleteImport, fetchImports, fetchPreview, importFile, type ImportedFile } from "@/services/api";
import { isTauri } from "@/services/backend";
import { toast } from "@/stores/toastStore";
import { WatchedFoldersPanel } from "./WatchedFoldersPanel";

function formatSize(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** Explorer's "Copy as path" wraps the path in quotes. */
function cleanPath(p: string) {
  return p.trim().replace(/^"(.*)"$/, "$1");
}

function useImports() {
  const { ready } = useBackendReady();
  return useQuery({ queryKey: ["imports"], queryFn: fetchImports, enabled: ready, retry: false });
}

function useImportMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: importFile,
    onSuccess: (f) => {
      void qc.invalidateQueries({ queryKey: ["imports"] });
      void qc.invalidateQueries({ queryKey: ["overview"] });
      if (f.duplicate) toast.info("Already imported", `${f.display_name} has the same content as an earlier import.`);
      else if (f.status === "rejected") toast.error(`Could not import ${f.display_name}`, f.error_message ?? undefined);
      else toast.success(`Imported ${f.display_name}`, `${f.tables.length} table(s), ${f.warnings.length} warning(s)`);
    },
    onError: (e) => toast.error("Import failed", e instanceof Error ? e.message : String(e)),
  });
}

const SUPPORTED_FILTERS = [
  {
    name: "Supported KPI documents",
    extensions: ["csv", "tsv", "xlsx", "xlsm", "xls", "docx", "pdf", "sqlite", "sqlite3", "db", "sql", "json", "txt", "png", "jpg", "jpeg", "tif", "tiff"],
  },
];

/** Tauri reports the real paths of files dropped on the window; the page never reads file contents. */
function useFileDrop(onPaths: (paths: string[]) => void) {
  const [hovering, setHovering] = useState(false);
  const onPathsRef = useRef(onPaths);
  onPathsRef.current = onPaths;

  useEffect(() => {
    if (!isTauri()) return;
    let unlisten: (() => void) | undefined;
    let cancelled = false;
    void import("@tauri-apps/api/webview")
      .then(async ({ getCurrentWebview }) => {
        const un = await getCurrentWebview().onDragDropEvent((e) => {
          const p = e.payload;
          if (p.type === "enter" || p.type === "over") setHovering(true);
          else if (p.type === "leave") setHovering(false);
          else if (p.type === "drop") {
            setHovering(false);
            onPathsRef.current(p.paths);
          }
        });
        if (cancelled) un();
        else unlisten = un;
      })
      .catch(() => {
        /* drag and drop is optional; browse and pasting a path still work */
      });
    return () => {
      cancelled = true;
      unlisten?.();
    };
  }, []);
  return hovering;
}

function PreviewPanel({ file }: { file: ImportedFile }) {
  const preview = useQuery({ queryKey: ["preview", file.id], queryFn: () => fetchPreview(file.id, 50), retry: false });
  return (
    <Card aria-label={`Preview of ${file.display_name}`}>
      <CardTitle>Preview: {file.display_name}</CardTitle>
      {file.warnings.length > 0 && (
        <ul className="mb-4 space-y-1 rounded-md bg-warning/10 p-3 text-sm" aria-label="Import warnings">
          {file.warnings.map((w, i) => (
            <li key={i}>
              <span className="font-mono text-xs">{w.code}</span> {w.message}
              {w.location ? ` (${w.location})` : ""}
            </li>
          ))}
        </ul>
      )}
      {preview.isError ? (
        <ErrorState title="Could not load the preview" message={preview.error.message} onRetry={() => preview.refetch()} />
      ) : !preview.data ? (
        <LoadingState label="Reading the file…" />
      ) : (
        <div className="space-y-6">
          {preview.data.tables.map((t) => (
            <div key={t.name}>
              <p className="mb-1 text-sm font-medium">
                {t.name}{" "}
                <span className="font-normal text-muted-foreground">
                  {t.has_named_columns ? t.row_count - 1 : t.row_count} rows × {t.column_count} columns
                  {t.truncated ? " (showing the first rows)" : ""}
                </span>
              </p>
              <div className="max-h-72 overflow-auto rounded-md border border-border">
                <table className="w-full text-left text-xs">
                  <tbody>
                    {t.rows.map((r, ri) => (
                      <tr key={ri} className={ri === (t.header_row_hint ?? -1) ? "bg-muted font-medium" : "border-t border-border"}>
                        {r.map((c, ci) => (
                          <td key={ci} className="whitespace-nowrap px-2 py-1">
                            {c === null ? <span className="text-muted-foreground">·</span> : String(c)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))}
          {preview.data.text_length > 0 && (
            <div>
              <p className="mb-1 text-sm font-medium">
                Text <span className="font-normal text-muted-foreground">({preview.data.text_length.toLocaleString()} characters)</span>
              </p>
              <pre className="max-h-60 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-muted/40 p-3 text-xs">
                {preview.data.text_excerpt}
              </pre>
            </div>
          )}
          {preview.data.tables.length === 0 && preview.data.text_length === 0 && (
            <p className="text-sm text-muted-foreground">Nothing readable was found in this file.</p>
          )}
        </div>
      )}
    </Card>
  );
}

export function DocumentManagerPage() {
  const imports = useImports();
  const importer = useImportMutation();
  const qc = useQueryClient();
  const [path, setPath] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const remove = useMutation({
    mutationFn: deleteImport,
    onSuccess: (_d, id) => {
      if (selectedId === id) setSelectedId(null);
      void qc.invalidateQueries({ queryKey: ["imports"] });
      void qc.invalidateQueries({ queryKey: ["overview"] });
      toast.success("Import record removed", "The original file was not touched.");
    },
    onError: (e) => toast.error("Could not remove the record", e instanceof Error ? e.message : String(e)),
  });

  const hovering = useFileDrop((paths) => paths.forEach((p) => importer.mutate(p)));
  const selected = imports.data?.find((f) => f.id === selectedId && f.status === "imported") ?? null;

  function submit(e: FormEvent) {
    e.preventDefault();
    const p = cleanPath(path);
    if (!p) return;
    importer.mutate(p, { onSuccess: () => setPath("") });
  }

  async function browse() {
    if (!isTauri()) return;
    try {
      const picked = await open({ multiple: true, directory: false, filters: SUPPORTED_FILTERS });
      if (!picked) return;
      const list = Array.isArray(picked) ? picked : [picked];
      list.forEach((p) => importer.mutate(p));
    } catch (e) {
      toast.error("Could not open file picker", e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <Card className={hovering ? "border-primary bg-primary/5" : ""}>
        <CardTitle>Import a file</CardTitle>
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 text-sm text-muted-foreground">
            <FileUp className="h-5 w-5 shrink-0" aria-hidden />
            <p>
              Browse, drop files onto this window, or paste a file path below. Files are read where they are and never copied,
              moved or changed. Supported: CSV, XLSX/XLS, DOCX, PDF, SQLite/SQL, JSON, TXT and images (OCR).
            </p>
          </div>
          <Button type="button" variant="outline" onClick={() => void browse()} disabled={!isTauri() || importer.isPending}>
            <FolderOpen className="h-4 w-4" aria-hidden /> Browse files
          </Button>
        </div>
        <form onSubmit={submit} className="mt-4 flex gap-2">
          <input
            aria-label="File path"
            value={path}
            onChange={(e) => setPath(e.target.value)}
            placeholder="C:\Reports\kpi_q1.xlsx"
            className="h-9 flex-1 rounded-md border border-border bg-background px-3 text-sm"
          />
          <Button type="submit" disabled={!path.trim() || importer.isPending}>
            {importer.isPending ? "Importing…" : "Import"}
          </Button>
        </form>
      </Card>

      <Card>
        <CardTitle>Imported files</CardTitle>
        {imports.isError ? (
          <ErrorState title="Could not load imports" message={imports.error.message} onRetry={() => imports.refetch()} />
        ) : !imports.data ? (
          <LoadingState />
        ) : imports.data.length === 0 ? (
          <EmptyState title="No files imported yet" description="Drop a file here or paste its path above to inspect it." />
        ) : (
          <ul className="divide-y divide-border text-sm">
            {imports.data.map((f) => (
              <li key={f.id} className="flex items-center gap-3 py-2">
                <button
                  type="button"
                  className="min-w-0 flex-1 text-left hover:underline disabled:no-underline"
                  disabled={f.status !== "imported"}
                  onClick={() => setSelectedId(f.id)}
                  aria-label={`Open ${f.display_name}`}
                >
                  <span className="block truncate font-medium">{f.display_name}</span>
                  <span className="block text-xs text-muted-foreground">
                    {f.status === "imported"
                      ? `${(f.kind ?? "").toUpperCase()} · ${formatSize(f.size_bytes)} · ${f.tables.length} table(s)`
                      : (f.error_message ?? "Rejected")}
                  </span>
                </button>
                {f.status === "rejected" ? (
                  <StatusPill tone="error">Rejected</StatusPill>
                ) : f.warnings.length > 0 ? (
                  <StatusPill tone="warn">{f.warnings.length} warning(s)</StatusPill>
                ) : (
                  <StatusPill tone="ok">Imported</StatusPill>
                )}
                <ConfirmDialog
                  trigger={
                    <Button variant="ghost" size="icon" aria-label={`Remove ${f.display_name}`}>
                      <Trash2 className="h-4 w-4" aria-hidden />
                    </Button>
                  }
                  title="Remove this import record?"
                  description="Only the record is removed. The original file stays where it is."
                  confirmLabel="Remove"
                  onConfirm={() => remove.mutate(f.id)}
                />
              </li>
            ))}
          </ul>
        )}
      </Card>

      {selected && <PreviewPanel key={selected.id} file={selected} />}

      <WatchedFoldersPanel />
    </div>
  );
}
