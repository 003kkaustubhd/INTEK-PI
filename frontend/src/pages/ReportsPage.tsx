import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, FileCode2, FileSpreadsheet, FileText, FolderOpen, Plus, Table, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { ExportToDropdown } from "@/components/common/ExportToDropdown";
import { EmptyState, ErrorState, LoadingState, StatusPill } from "@/components/common/States";
import { useBackendReady } from "@/hooks/useBackend";
import {
  deleteReportHistory,
  fetchReportHistory,
  fetchReportTemplates,
  fetchStorageInventory,
  generateReport,
  saveReportTemplate,
  type ReportHistory,
} from "@/services/api";
import { isTauri, openReportFile, openReportFolder } from "@/services/backend";
import { toast } from "@/stores/toastStore";

const ALL_SHEETS = [
  "Raw_Data",
  "Cleaned_Data",
  "Employee_Summary",
  "Department_Summary",
  "KPI_Analysis",
  "Monthly_Trends",
  "Dashboard_Data",
  "Data_Quality_Report",
] as const;

function formatSize(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function ReportsPage() {
  const { ready } = useBackendReady();
  const qc = useQueryClient();

  const templates = useQuery({ queryKey: ["report-templates"], queryFn: fetchReportTemplates, enabled: ready, retry: false });
  const history = useQuery({ queryKey: ["report-history"], queryFn: fetchReportHistory, enabled: ready, retry: false });
  const storage = useQuery({ queryKey: ["privacy-storage"], queryFn: fetchStorageInventory, enabled: ready, retry: false });

  const [templateId, setTemplateId] = useState<number | undefined>(undefined);
  const [utf8Bom, setUtf8Bom] = useState(true);
  const [selected, setSelected] = useState<ReportHistory | null>(null);

  // Template creator form state
  const [tName, setTName] = useState("");
  const [tTitle, setTTitle] = useState("");
  const [tBrand, setTBrand] = useState("INTEK-PI · Local-First Analytics");
  const [tSheets, setTSheets] = useState<string[]>([...ALL_SHEETS]);

  const gen = useMutation({
    mutationFn: generateReport,
    onSuccess: (r) => {
      setSelected(r);
      void qc.invalidateQueries({ queryKey: ["report-history"] });
      void qc.invalidateQueries({ queryKey: ["overview"] });
      toast.success(`Generated ${r.format.toUpperCase()} report`, `${r.record_count} records · ${formatSize(r.size_bytes)}`);
    },
    onError: (e) => toast.error("Could not generate report", e instanceof Error ? e.message : String(e)),
  });

  const remove = useMutation({
    mutationFn: deleteReportHistory,
    onSuccess: (_d, id) => {
      if (selected?.id === id) setSelected(null);
      void qc.invalidateQueries({ queryKey: ["report-history"] });
      void qc.invalidateQueries({ queryKey: ["overview"] });
      toast.success("Report deleted");
    },
    onError: (e) => toast.error("Could not delete report", e instanceof Error ? e.message : String(e)),
  });

  const saveTpl = useMutation({
    mutationFn: saveReportTemplate,
    onSuccess: (t) => {
      setTName("");
      setTTitle("");
      setTemplateId(t.id);
      void qc.invalidateQueries({ queryKey: ["report-templates"] });
      toast.success(`Saved template "${t.name}"`);
    },
    onError: (e) => toast.error("Could not save template", e instanceof Error ? e.message : String(e)),
  });

  function toggleSheet(name: string) {
    setTSheets((prev) => (prev.includes(name) ? prev.filter((s) => s !== name) : [...prev, name]));
  }

  function submitTemplate(e: FormEvent) {
    e.preventDefault();
    if (!tName.trim() || !tTitle.trim() || tSheets.length === 0) return;
    saveTpl.mutate({ name: tName.trim(), title: tTitle.trim(), branding_text: tBrand.trim(), sheets: tSheets, include_bom: utf8Bom });
  }

  async function handleOpenFolder(path: string) {
    if (!isTauri()) return;
    try {
      await openReportFolder(path);
    } catch (e) {
      toast.error("Could not open folder", e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <Card className="space-y-4">
        <CardTitle>Generate report</CardTitle>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-sm">
            <span className="text-muted-foreground">Template</span>
            <select
              aria-label="Report template"
              value={templateId ?? ""}
              onChange={(e) => setTemplateId(e.target.value ? Number(e.target.value) : undefined)}
              className="h-9 rounded-md border border-border bg-background px-2 text-sm"
            >
              {(templates.data ?? []).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex cursor-pointer items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={utf8Bom}
              onChange={(e) => setUtf8Bom(e.target.checked)}
              className="h-4 w-4 accent-[var(--primary)]"
            />
            <span>UTF-8 BOM (CSV for Excel)</span>
          </label>
        </div>

        <div className="flex flex-wrap gap-2">
          <Button disabled={gen.isPending} onClick={() => gen.mutate({ format: "xlsx", template_id: templateId })}>
            <FileSpreadsheet className="h-4 w-4" aria-hidden /> Generate Excel (.xlsx)
          </Button>
          <Button variant="outline" disabled={gen.isPending} onClick={() => gen.mutate({ format: "csv", template_id: templateId, utf8_bom: utf8Bom })}>
            <Table className="h-4 w-4" aria-hidden /> Generate CSV bundle
          </Button>
          <Button variant="outline" disabled={gen.isPending} onClick={() => gen.mutate({ format: "pdf", template_id: templateId })}>
            <FileText className="h-4 w-4" aria-hidden /> Generate PDF summary
          </Button>
          <Button variant="outline" disabled={gen.isPending} onClick={() => gen.mutate({ format: "html", template_id: templateId })}>
            <FileCode2 className="h-4 w-4" aria-hidden /> Generate Interactive HTML
          </Button>
          <ExportToDropdown />
        </div>
        {storage.data?.reports_dir && (
          <div className="mt-3 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
            <FolderOpen className="h-3.5 w-3.5 shrink-0" aria-hidden />
            <span>Saving reports to:</span>
            <span className="truncate font-mono text-foreground">{storage.data.reports_dir}</span>
            <span>·</span>
            <Link to="/settings" className="text-primary hover:underline">
              Change
            </Link>
          </div>
        )}
      </Card>

      <Card>
        <CardTitle>Report history</CardTitle>
        {history.isError ? (
          <ErrorState title="Could not load report history" message={history.error.message} onRetry={() => history.refetch()} />
        ) : !history.data ? (
          <LoadingState />
        ) : history.data.length === 0 ? (
          <EmptyState
            title="No reports generated yet"
            description="Process your imported files in Data Processing, then generate an Excel workbook, CSV bundle, or PDF summary above."
          />
        ) : (
          <ul className="divide-y divide-border text-sm">
            {history.data.map((r) => (
              <li key={r.id} className="flex items-center gap-3 py-2">
                <button
                  type="button"
                  onClick={() => setSelected(r)}
                  className="min-w-0 flex-1 text-left hover:underline"
                  aria-label={`Inspect ${r.title} (${r.format})`}
                >
                  <span className="block truncate font-medium">
                    {r.title} <span className="font-normal text-muted-foreground">· {r.template_name}</span>
                  </span>
                  <span className="block text-xs text-muted-foreground">
                    {r.record_count} records · {formatSize(r.size_bytes)} · {new Date(r.created_at).toLocaleString()}
                  </span>
                </button>
                <StatusPill tone="neutral">{r.format.toUpperCase()}</StatusPill>
                {r.format !== "csv" && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={!isTauri()}
                    onClick={() =>
                      void openReportFile(r.output_path).catch((e: Error) =>
                        toast.error("Could not open report", e.message),
                      )
                    }
                    aria-label={`Open ${r.title}`}
                  >
                    <ExternalLink className="h-4 w-4" aria-hidden /> Open
                  </Button>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!isTauri()}
                  onClick={() => void handleOpenFolder(r.output_path)}
                  aria-label={`Open folder for ${r.title}`}
                >
                  <FolderOpen className="h-4 w-4" aria-hidden /> Open folder
                </Button>
                <ConfirmDialog
                  trigger={
                    <Button variant="ghost" size="icon" aria-label={`Delete report ${r.id}`}>
                      <Trash2 className="h-4 w-4" aria-hidden />
                    </Button>
                  }
                  title="Delete this generated report?"
                  description="Removes the history record and deletes the generated report file from the app-data reports folder. Your original input files are never touched."
                  confirmLabel="Delete"
                  onConfirm={() => remove.mutate(r.id)}
                />
              </li>
            ))}
          </ul>
        )}
      </Card>

      {selected && (
        <Card aria-label="Report metadata preview">
          <CardTitle>Report details: {selected.title}</CardTitle>
          <dl className="grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
            <div>
              <dt className="text-muted-foreground">Format / Template</dt>
              <dd className="font-medium">
                {selected.format.toUpperCase()} · {selected.template_name}
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">SHA-256</dt>
              <dd className="font-mono">{selected.sha256.slice(0, 24)}…</dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-muted-foreground">Output path</dt>
              <dd className="break-all font-mono">{selected.output_path}</dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-muted-foreground">Source files ({selected.inputs.length})</dt>
              <dd>{selected.inputs.join(", ") || "—"}</dd>
            </div>
          </dl>
        </Card>
      )}

      <Card>
        <CardTitle>Save custom report template</CardTitle>
        <form onSubmit={submitTemplate} className="space-y-3">
          <div className="grid gap-2 sm:grid-cols-3">
            <input
              aria-label="Template name"
              placeholder="Executive Quarterly"
              value={tName}
              onChange={(e) => setTName(e.target.value)}
              className="h-9 rounded-md border border-border bg-background px-3 text-sm"
            />
            <input
              aria-label="Report title"
              placeholder="Q1 Executive KPI Summary"
              value={tTitle}
              onChange={(e) => setTTitle(e.target.value)}
              className="h-9 rounded-md border border-border bg-background px-3 text-sm"
            />
            <input
              aria-label="Branding text"
              value={tBrand}
              onChange={(e) => setTBrand(e.target.value)}
              className="h-9 rounded-md border border-border bg-background px-3 text-sm"
            />
          </div>
          <div className="flex flex-wrap gap-3 text-xs">
            {ALL_SHEETS.map((s) => (
              <label key={s} className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={tSheets.includes(s)}
                  onChange={() => toggleSheet(s)}
                  className="h-3.5 w-3.5 accent-[var(--primary)]"
                />
                <span>{s}</span>
              </label>
            ))}
          </div>
          <Button type="submit" size="sm" disabled={saveTpl.isPending || !tName.trim() || !tTitle.trim() || tSheets.length === 0}>
            <Plus className="h-4 w-4" aria-hidden /> Save template
          </Button>
        </form>
      </Card>
    </div>
  );
}
