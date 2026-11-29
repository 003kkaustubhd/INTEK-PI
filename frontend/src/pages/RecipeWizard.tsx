import { useMutation, useQuery } from "@tanstack/react-query";
import { CheckCircle2, Mail, Search, Sparkles, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { StatusPill } from "@/components/common/States";
import {
  connectGmail,
  fetchGmailStatus,
  wizardComplete,
  wizardDiscover,
  type WizardSample,
} from "@/services/api";
import { toast } from "@/stores/toastStore";

const FILE_TYPES = ["csv", "xlsx", "xls", "pdf"] as const;
const CANONICAL = ["employee_id", "employee_name", "department", "period", "kpi_name", "target", "actual", "unit"];

export function RecipeWizard({ onClose, onCompleted }: { onClose: () => void; onCompleted: () => void }) {
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [sendersText, setSendersText] = useState("");
  const [subjectKeywords, setSubjectKeywords] = useState("");
  const [selectedTypes, setSelectedTypes] = useState<string[]>(["csv", "xlsx"]);
  const [filenamePattern, setFilenamePattern] = useState("");
  const [samples, setSamples] = useState<WizardSample[]>([]);
  const [mappings, setMappings] = useState<Record<string, Record<string, string>>>({});

  const gmailStatus = useQuery({ queryKey: ["gmail-status"], queryFn: fetchGmailStatus, retry: false });

  const connectMut = useMutation({
    mutationFn: connectGmail,
    onSuccess: () => {
      void gmailStatus.refetch();
      toast.success("Gmail connected");
    },
    onError: (e) => toast.error("Could not connect Gmail", e instanceof Error ? e.message : String(e)),
  });

  const discoverMut = useMutation({
    mutationFn: () =>
      wizardDiscover({
        senders: sendersText
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        subject_keywords: subjectKeywords.trim() || undefined,
        attachment_types: selectedTypes,
        filename_pattern: filenamePattern.trim() || undefined,
      }),
    onSuccess: (res) => {
      setSamples(res.samples);
      const initMaps: Record<string, Record<string, string>> = {};
      for (const s of res.samples) initMaps[s.layout_key] = { ...s.suggested_mapping };
      setMappings(initMaps);
      if (res.samples.length === 0) {
        toast.info("No matching samples found", res.message ?? "Try broadening your sender or file filters.");
      } else {
        setStep(3);
      }
    },
    onError: (e) => toast.error("Sample discovery failed", e instanceof Error ? e.message : String(e)),
  });

  const completeMut = useMutation({
    mutationFn: () => {
      const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
      return wizardComplete({
        senders: sendersText
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        subject_keywords: subjectKeywords.trim() || undefined,
        attachment_types: selectedTypes,
        filename_pattern: filenamePattern.trim() || undefined,
        timezone: tz,
        approved_mappings: samples.map((s) => ({
          layout_key: s.layout_key,
          header_row: s.header_row,
          headers: s.headers,
          mapping: mappings[s.layout_key] ?? s.suggested_mapping,
          confidences: s.confidences,
        })),
        register_worker: true,
      });
    },
    onSuccess: (res) => {
      toast.success("Automation ready", `${res.recipe.name} scheduled daily. ${res.worker_message}`);
      onCompleted();
    },
    onError: (e) => toast.error("Could not finish setup", e instanceof Error ? e.message : String(e)),
  });

  const isGmailConnected = gmailStatus.data?.status === "connected";

  function toggleType(t: string) {
    setSelectedTypes((prev) => (prev.includes(t) ? prev.filter((x) => x !== t) : [...prev, t]));
  }

  return (
    <Card className="border-primary/40" data-testid="recipe-wizard">
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-primary" />
          <CardTitle>Guided Automation Setup (Step {step} of 3)</CardTitle>
        </div>
        <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close wizard">
          <X className="h-4 w-4" />
        </Button>
      </div>

      {step === 1 && (
        <div className="space-y-4">
          <p className="text-xs text-muted-foreground">
            One-time setup: connect your Gmail account (read-only), tell us who sends your KPI reports, and confirm the auto-detected layout once. Daily schedule, default reports, and background login worker are configured automatically.
          </p>
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-muted/20 p-3">
            <div className="flex items-center gap-2 text-sm">
              <Mail className="h-4 w-4 text-muted-foreground" />
              <span>
                Gmail status:{" "}
                {isGmailConnected ? (
                  <StatusPill tone="ok">Connected ({gmailStatus.data?.account_email})</StatusPill>
                ) : (
                  <StatusPill tone="warn">Not connected</StatusPill>
                )}
              </span>
            </div>
            {!isGmailConnected && (
              <div className="flex items-center gap-2">
                {gmailStatus.data?.has_client_config ? (
                  <Button size="sm" onClick={() => connectMut.mutate()} disabled={connectMut.isPending}>
                    Connect Gmail
                  </Button>
                ) : (
                  <Link to="/email">
                    <Button size="sm" variant="outline">
                      Configure OAuth in Email Manager
                    </Button>
                  </Link>
                )}
              </div>
            )}
          </div>
          <div className="flex justify-end">
            <Button size="sm" onClick={() => setStep(2)} disabled={!isGmailConnected}>
              Next: Sender &amp; Files
            </Button>
          </div>
        </div>
      )}

      {step === 2 && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="text-xs">
              <span className="font-medium">Sender email address(es) (comma-separated)</span>
              <input
                aria-label="Wizard sender emails"
                value={sendersText}
                onChange={(e) => setSendersText(e.target.value)}
                placeholder="hr@company.com, ops@company.com"
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
              />
            </label>
            <label className="text-xs">
              <span className="font-medium">Subject keywords (optional)</span>
              <input
                aria-label="Wizard subject keywords"
                value={subjectKeywords}
                onChange={(e) => setSubjectKeywords(e.target.value)}
                placeholder="Monthly KPI"
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
              />
            </label>
            <div className="text-xs">
              <span className="block font-medium">File types to import</span>
              <div className="mt-1.5 flex flex-wrap gap-3">
                {FILE_TYPES.map((t) => (
                  <label key={t} className="flex items-center gap-1 uppercase">
                    <input
                      type="checkbox"
                      checked={selectedTypes.includes(t)}
                      onChange={() => toggleType(t)}
                    />
                    {t}
                  </label>
                ))}
              </div>
            </div>
            <label className="text-xs">
              <span className="font-medium">Filename pattern (optional)</span>
              <input
                aria-label="Wizard filename pattern"
                value={filenamePattern}
                onChange={(e) => setFilenamePattern(e.target.value)}
                placeholder="kpi_*.xlsx"
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
              />
            </label>
          </div>

          <div className="flex justify-between">
            <Button variant="ghost" size="sm" onClick={() => setStep(1)}>
              Back
            </Button>
            <Button
              size="sm"
              onClick={() => discoverMut.mutate()}
              disabled={discoverMut.isPending || selectedTypes.length === 0}
            >
              <Search className="h-3.5 w-3.5" />
              {discoverMut.isPending ? "Searching Gmail & detecting layout…" : "Find sample & detect layout"}
            </Button>
          </div>
        </div>
      )}

      {step === 3 && (
        <div className="space-y-4">
          <p className="text-xs text-muted-foreground">
            Confirm the auto-detected column mapping once. Future emails with this layout will process automatically without asking.
          </p>
          {samples.map((s) => {
            const curMap = mappings[s.layout_key] ?? s.suggested_mapping;
            return (
              <div key={s.layout_key} className="space-y-3 rounded-md border border-border p-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-semibold">
                    {s.filename} ({s.table_name})
                  </span>
                  <StatusPill tone="ok">Confidence {(s.overall_confidence * 100).toFixed(0)}%</StatusPill>
                </div>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  {s.headers.map((h, idx) => (
                    <label key={idx} className="flex flex-col gap-1">
                      <span className="truncate font-medium text-muted-foreground">{h || `Col ${idx + 1}`}</span>
                      <select
                        value={curMap[String(idx)] ?? ""}
                        onChange={(e) =>
                          setMappings((prev) => ({
                            ...prev,
                            [s.layout_key]: { ...(prev[s.layout_key] ?? s.suggested_mapping), [String(idx)]: e.target.value },
                          }))
                        }
                        className="h-7 rounded border border-border bg-background px-1.5 text-xs"
                      >
                        <option value="">(Ignore)</option>
                        {CANONICAL.map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </select>
                    </label>
                  ))}
                </div>
                {s.kpi_preview.length > 0 && (
                  <div className="overflow-x-auto">
                    <p className="mb-1 font-medium text-muted-foreground">KPI Preview (first {s.kpi_preview.length} rows)</p>
                    <table className="w-full text-left text-[11px]">
                      <thead className="border-b border-border text-muted-foreground">
                        <tr>
                          <th className="py-1 pr-2">Employee</th>
                          <th className="py-1 pr-2">Dept</th>
                          <th className="py-1 pr-2">KPI</th>
                          <th className="py-1 pr-2 text-right">Target</th>
                          <th className="py-1 pr-2 text-right">Actual</th>
                          <th className="py-1 text-right">Ach %</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {s.kpi_preview.map((row, ri) => (
                          <tr key={ri}>
                            <td className="py-1 pr-2">{String(row.employee_name ?? "—")}</td>
                            <td className="py-1 pr-2">{String(row.department ?? "—")}</td>
                            <td className="py-1 pr-2">{String(row.kpi_name ?? "—")}</td>
                            <td className="py-1 pr-2 text-right tabular-nums">{String(row.target ?? "—")}</td>
                            <td className="py-1 pr-2 text-right tabular-nums">{String(row.actual ?? "—")}</td>
                            <td className="py-1 text-right tabular-nums">
                              {row.achievement_pct != null ? `${Number(row.achievement_pct).toFixed(1)}%` : "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            );
          })}

          <div className="flex justify-between">
            <Button variant="ghost" size="sm" onClick={() => setStep(2)}>
              Back
            </Button>
            <Button size="sm" onClick={() => completeMut.mutate()} disabled={completeMut.isPending}>
              <CheckCircle2 className="h-3.5 w-3.5" />
              {completeMut.isPending ? "Creating recipe…" : "Confirm & Activate Automation"}
            </Button>
          </div>
        </div>
      )}
    </Card>
  );
}
