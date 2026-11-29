import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Cloud, Copy, ExternalLink, HardDrive, Send, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/common/Button";
import { Card } from "@/components/common/Card";
import { StatusPill } from "@/components/common/States";
import {
  executeExport,
  fetchExportDestinations,
  previewExport,
  type ExportDestinationInfo,
  type ExportPreview,
  type ExportResult,
} from "@/services/api";
import { openExternalUrl } from "@/services/backend";
import { toast } from "@/stores/toastStore";

export function ExportToDropdown() {
  const qc = useQueryClient();
  const destsQ = useQuery({ queryKey: ["export-destinations"], queryFn: fetchExportDestinations, retry: false });

  const [selectedDest, setSelectedDest] = useState<ExportDestinationInfo | null>(null);
  const [anonymizeMode, setAnonymizeMode] = useState<"none" | "pseudonymize" | "anonymize">("none");
  const [excludedText, setExcludedText] = useState("");
  const [consentChecked, setConsentChecked] = useState(false);
  const [preview, setPreview] = useState<ExportPreview | null>(null);
  const [result, setResult] = useState<ExportResult | null>(null);

  const previewMut = useMutation({
    mutationFn: ({ dest, anon, excl }: { dest: ExportDestinationInfo; anon: string; excl: string }) =>
      previewExport({
        destination_id: dest.id,
        anonymize_mode: anon,
        excluded_fields: excl
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      }),
    onSuccess: (p) => {
      setPreview(p);
      setConsentChecked(false);
    },
    onError: (e) => toast.error("Could not build export preview", e instanceof Error ? e.message : String(e)),
  });

  const execMut = useMutation({
    mutationFn: () => {
      if (!selectedDest || !preview) throw new Error("No preview ready.");
      return executeExport({
        destination_id: selectedDest.id,
        anonymize_mode: anonymizeMode,
        excluded_fields: excludedText
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        approved: selectedDest.requires_approval ? consentChecked : true,
        approved_payload_hash: preview.payload_hash,
      });
    },
    onSuccess: (res) => {
      setResult(res);
      void qc.invalidateQueries({ queryKey: ["export-audit"] });
      void qc.invalidateQueries({ queryKey: ["export-profiles"] });
      toast.success(`Exported to ${selectedDest?.name}`, `${res.row_count} row(s) delivered.`);
    },
    onError: (e) => toast.error("Export failed", e instanceof Error ? e.message : String(e)),
  });

  const dests = destsQ.data ?? [];
  const locals = dests.filter((d) => d.group === "local");
  const clouds = dests.filter((d) => d.group === "cloud");

  function onPickDestination(id: string) {
    if (!id) return;
    const found = dests.find((d) => d.id === id);
    if (!found) return;
    setSelectedDest(found);
    setResult(null);
    setPreview(null);
    previewMut.mutate({ dest: found, anon: anonymizeMode, excl: excludedText });
  }

  function closeModal() {
    setSelectedDest(null);
    setPreview(null);
    setResult(null);
    setConsentChecked(false);
  }

  return (
    <>
      <div className="inline-flex items-center gap-1.5">
        <Send className="h-3.5 w-3.5 text-muted-foreground" aria-hidden />
        <select
          aria-label="Export to destination"
          value=""
          onChange={(e) => onPickDestination(e.target.value)}
          className="h-8 rounded-md border border-border bg-background px-2 text-xs font-medium text-foreground"
        >
          <option value="">Export to…</option>
          {locals.length > 0 && (
            <optgroup label="Local (no internet)">
              {locals.map((d) => (
                <option key={d.id} value={d.id} disabled={!d.status.available}>
                  {d.name}
                  {!d.status.available && d.status.reason ? ` — ${d.status.reason}` : ""}
                </option>
              ))}
            </optgroup>
          )}
          {clouds.length > 0 && (
            <optgroup label="Cloud (needs approval)">
              {clouds.map((d) => (
                <option key={d.id} value={d.id} disabled={!d.status.available}>
                  {d.name}
                  {!d.status.available && d.status.reason ? ` — ${d.status.reason}` : ""}
                </option>
              ))}
            </optgroup>
          )}
        </select>
      </div>

      {selectedDest && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          role="dialog"
          aria-label={`Export preview for ${selectedDest.name}`}
        >
          <Card className="max-h-[90vh] w-full max-w-2xl overflow-y-auto space-y-4">
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
                  {selectedDest.group === "cloud" ? <Cloud className="h-4 w-4 text-primary" /> : <HardDrive className="h-4 w-4 text-primary" />}
                  <h2 className="text-sm font-semibold">Export to {selectedDest.name}</h2>
                  <StatusPill tone={selectedDest.group === "cloud" ? "warn" : "ok"}>
                    {selectedDest.group === "cloud" ? "Cloud · Approval required" : "Local · No internet"}
                  </StatusPill>
                </div>
                <p className="mt-0.5 text-xs text-muted-foreground">{preview?.remote_storage_note ?? selectedDest.description}</p>
              </div>
              <Button variant="ghost" size="icon" onClick={closeModal} aria-label="Close export dialog">
                <X className="h-4 w-4" />
              </Button>
            </div>

            {/* Privacy Controls */}
            <div className="grid grid-cols-1 gap-3 rounded-md border border-border bg-muted/20 p-3 text-xs sm:grid-cols-2">
              <label>
                <span className="font-medium">Employee identifiers</span>
                <select
                  aria-label="Anonymization mode"
                  value={anonymizeMode}
                  onChange={(e) => {
                    const next = e.target.value as "none" | "pseudonymize" | "anonymize";
                    setAnonymizeMode(next);
                    previewMut.mutate({ dest: selectedDest, anon: next, excl: excludedText });
                  }}
                  className="mt-1 h-8 w-full rounded border border-border bg-background px-2 text-xs"
                >
                  <option value="none">Include as-is</option>
                  <option value="pseudonymize">Pseudonymize (EMP-XXXXXXXX)</option>
                  <option value="anonymize">Anonymize (strip ID/Name columns)</option>
                </select>
              </label>
              <label>
                <span className="font-medium">Exclude fields (comma-separated)</span>
                <div className="mt-1 flex gap-1">
                  <input
                    aria-label="Exclude fields"
                    value={excludedText}
                    onChange={(e) => setExcludedText(e.target.value)}
                    placeholder="Department, Variance"
                    className="h-8 flex-1 rounded border border-border bg-background px-2 text-xs"
                  />
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => previewMut.mutate({ dest: selectedDest, anon: anonymizeMode, excl: excludedText })}
                  >
                    Refresh
                  </Button>
                </div>
              </label>
            </div>

            {/* Preview Payload */}
            {previewMut.isPending ? (
              <p className="text-xs text-muted-foreground">Building exact export preview…</p>
            ) : preview ? (
              <div className="space-y-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-border p-2.5">
                  <span>
                    <strong>Target:</strong> {preview.target_summary}
                  </span>
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {preview.total_rows} row(s) · SHA-256 {preview.payload_hash.slice(0, 12)}…
                  </span>
                </div>
                <p className="text-muted-foreground">
                  <strong>Fields included:</strong> {preview.fields_included.join(", ")}
                </p>
                {preview.tables.map((t) => (
                  <div key={t.name} className="rounded border border-border p-2">
                    <p className="mb-1 font-medium">
                      {t.name} <span className="text-muted-foreground">({t.row_count} rows, showing up to 5)</span>
                    </p>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-[11px]">
                        <thead className="border-b border-border text-muted-foreground">
                          <tr>
                            {t.columns.map((c) => (
                              <th key={c} className="py-1 pr-2">
                                {c}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border">
                          {t.sample_rows.map((row, ri) => (
                            <tr key={ri}>
                              {row.map((cell, ci) => (
                                <td key={ci} className="py-1 pr-2">
                                  {cell === null ? "—" : String(cell)}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))}
              </div>
            ) : null}

            {/* Result Banner */}
            {result && (
              <div className="space-y-2 rounded-md border border-primary/40 bg-primary/5 p-3 text-xs">
                <div className="flex items-center gap-2 font-medium">
                  <CheckCircle2 className="h-4 w-4 text-primary" />
                  <span>
                    Export complete ({result.status}) · {result.row_count} row(s)
                  </span>
                </div>
                {result.local_paths.length > 0 && (
                  <p className="font-mono text-[11px] text-muted-foreground">{result.local_paths.join(" · ")}</p>
                )}
                {result.looker_url && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <Button
                      type="button"
                      size="sm"
                      onClick={() =>
                        void openExternalUrl(result.looker_url!).catch((e: Error) =>
                          toast.error("Could not open browser", e.message),
                        )
                      }
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                      Open in Looker Studio
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        void navigator.clipboard?.writeText(result.looker_url!);
                        toast.info("Looker Studio URL copied");
                      }}
                    >
                      <Copy className="h-3.5 w-3.5" />
                      Copy link
                    </Button>
                  </div>
                )}
                {result.remote_url && (
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 truncate font-mono text-[11px] text-primary underline"
                      onClick={() =>
                        void openExternalUrl(result.remote_url!).catch((e: Error) =>
                          toast.error("Could not open browser", e.message),
                        )
                      }
                    >
                      <ExternalLink className="h-3 w-3 shrink-0" />
                      {result.remote_url}
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* Approval Checkbox + Action Buttons */}
            {!result && preview && (
              <div className="space-y-3 border-t border-border pt-3">
                {selectedDest.requires_approval && (
                  <label className="flex items-start gap-2 text-xs">
                    <input
                      type="checkbox"
                      checked={consentChecked}
                      onChange={(e) => setConsentChecked(e.target.checked)}
                      className="mt-0.5"
                    />
                    <span>
                      <ShieldCheck className="mr-1 inline h-3.5 w-3.5 text-primary" />I have reviewed the exact tables,
                      fields, and sample rows above and approve publishing this data to <strong>{selectedDest.name}</strong>.
                    </span>
                  </label>
                )}
                <div className="flex justify-end gap-2">
                  <Button variant="ghost" size="sm" onClick={closeModal}>
                    Cancel
                  </Button>
                  <Button
                    size="sm"
                    onClick={() => execMut.mutate()}
                    disabled={execMut.isPending || (selectedDest.requires_approval && !consentChecked)}
                  >
                    {execMut.isPending
                      ? "Exporting…"
                      : selectedDest.requires_approval
                        ? "Approve & Publish"
                        : "Export locally"}
                  </Button>
                </div>
              </div>
            )}
          </Card>
        </div>
      )}
    </>
  );
}
