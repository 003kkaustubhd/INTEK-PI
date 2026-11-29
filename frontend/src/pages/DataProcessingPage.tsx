import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Play } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { EmptyState, ErrorState, LoadingState, StatusPill } from "@/components/common/States";
import { useBackendReady } from "@/hooks/useBackend";
import {
  approveReview,
  fetchCleaningLog,
  fetchQualityIssues,
  fetchReviews,
  runProcessing,
  type MappingReview,
} from "@/services/api";
import { toast } from "@/stores/toastStore";

type Tab = "reviews" | "cleaning" | "issues";

function ReviewCard({
  review,
  canonicalFields,
  onApprove,
  busy,
}: {
  review: MappingReview;
  canonicalFields: string[];
  onApprove: (id: number, mapping: Record<string, string>) => void;
  busy: boolean;
}) {
  const [mapping, setMapping] = useState<Record<string, string>>(review.suggested_mapping);

  return (
    <Card className="space-y-4">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="font-medium">
            {review.source_file} <span className="text-muted-foreground">/ {review.source_table}</span>
          </p>
          <p className="text-xs text-muted-foreground">
            Layout <span className="font-mono">{review.layout_key.slice(0, 10)}</span> · header row {review.header_row + 1}
          </p>
        </div>
        <StatusPill tone={review.status === "needs_review" ? "warn" : review.status === "approved" ? "ok" : "neutral"}>
          {review.status === "needs_review" ? "Needs review" : review.status === "approved" ? "Approved" : "Non-KPI"}
        </StatusPill>
      </div>

      <div className="overflow-auto rounded-md border border-border">
        <table className="w-full text-left text-xs">
          <thead className="bg-muted text-muted-foreground">
            <tr>
              <th className="px-3 py-2">Source column</th>
              <th className="px-3 py-2">Sample values</th>
              <th className="px-3 py-2">Confidence</th>
              <th className="px-3 py-2">Maps to</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {review.headers.map((hdr, idx) => {
              const key = String(idx);
              const conf = review.confidences[key];
              const samples = review.sample_rows
                .slice(0, 3)
                .map((r) => r[idx])
                .filter((v) => v !== null && v !== undefined && String(v).trim() !== "")
                .map(String)
                .join(", ");
              return (
                <tr key={key}>
                  <td className="px-3 py-2 font-medium">{hdr}</td>
                  <td className="max-w-xs truncate px-3 py-2 text-muted-foreground">{samples || "·"}</td>
                  <td className="px-3 py-2 tabular-nums">
                    {conf !== undefined ? `${Math.round(conf * 100)}%` : "—"}
                  </td>
                  <td className="px-3 py-2">
                    <select
                      aria-label={`Map column ${hdr}`}
                      value={mapping[key] ?? ""}
                      onChange={(e) => setMapping({ ...mapping, [key]: e.target.value })}
                      className="h-8 rounded-md border border-border bg-background px-2 text-xs"
                    >
                      <option value="">(Ignore)</option>
                      {canonicalFields.map((f) => (
                        <option key={f} value={f}>
                          {f}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="flex justify-end">
        <Button size="sm" disabled={busy} onClick={() => onApprove(review.id, mapping)}>
          <Check className="h-4 w-4" aria-hidden /> Approve &amp; save profile
        </Button>
      </div>
    </Card>
  );
}

export function DataProcessingPage() {
  const { ready } = useBackendReady();
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>("reviews");

  const reviews = useQuery({ queryKey: ["processing-reviews"], queryFn: fetchReviews, enabled: ready, retry: false });
  const cleaning = useQuery({ queryKey: ["cleaning-log"], queryFn: fetchCleaningLog, enabled: ready, retry: false });
  const issues = useQuery({ queryKey: ["quality-issues"], queryFn: fetchQualityIssues, enabled: ready, retry: false });

  const invalidateAll = () => {
    void qc.invalidateQueries({ queryKey: ["processing-reviews"] });
    void qc.invalidateQueries({ queryKey: ["cleaning-log"] });
    void qc.invalidateQueries({ queryKey: ["quality-issues"] });
    void qc.invalidateQueries({ queryKey: ["kpi-records"] });
    void qc.invalidateQueries({ queryKey: ["analytics-summary"] });
    void qc.invalidateQueries({ queryKey: ["overview"] });
  };

  const run = useMutation({
    mutationFn: runProcessing,
    onSuccess: (s) => {
      invalidateAll();
      toast.success(
        "Processing complete",
        `${s.records_total} record(s), ${s.reviews_pending} awaiting review, ${s.quality_issues} issue(s).`,
      );
    },
    onError: (e) => toast.error("Processing failed", e instanceof Error ? e.message : String(e)),
  });

  const approve = useMutation({
    mutationFn: ({ id, mapping }: { id: number; mapping: Record<string, string> }) => approveReview(id, mapping),
    onSuccess: (s) => {
      invalidateAll();
      toast.success("Mapping profile saved", `Consolidated ${s.records_total} record(s).`);
    },
    onError: (e) => toast.error("Could not approve mapping", e instanceof Error ? e.message : String(e)),
  });

  const pendingReviews = reviews.data?.reviews.filter((r) => r.status === "needs_review") ?? [];
  const savedProfiles = reviews.data?.profiles ?? [];

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex gap-2" role="tablist" aria-label="Processing sections">
          {(
            [
              ["reviews", `Mapping review (${pendingReviews.length})`],
              ["cleaning", `Cleaning log (${cleaning.data?.length ?? 0})`],
              ["issues", `Quality issues (${issues.data?.length ?? 0})`],
            ] as const
          ).map(([id, label]) => (
            <Button
              key={id}
              role="tab"
              aria-selected={tab === id}
              variant={tab === id ? "default" : "outline"}
              size="sm"
              onClick={() => setTab(id)}
            >
              {label}
            </Button>
          ))}
        </div>
        <Button onClick={() => run.mutate()} disabled={run.isPending}>
          <Play className="h-4 w-4" aria-hidden /> {run.isPending ? "Processing…" : "Run processing"}
        </Button>
      </div>

      {tab === "reviews" && (
        <div className="space-y-4">
          {reviews.isError ? (
            <ErrorState title="Could not load mapping reviews" message={reviews.error.message} onRetry={() => reviews.refetch()} />
          ) : !reviews.data ? (
            <LoadingState />
          ) : pendingReviews.length === 0 ? (
            <EmptyState
              title="No layouts awaiting review"
              description="Import files in Document Manager and click Run processing. New layouts will appear here for one-time approval."
            />
          ) : (
            pendingReviews.map((rev) => (
              <ReviewCard
                key={rev.id}
                review={rev}
                canonicalFields={reviews.data.canonical_fields}
                busy={approve.isPending}
                onApprove={(id, mapping) => approve.mutate({ id, mapping })}
              />
            ))
          )}

          {savedProfiles.length > 0 && (
            <Card>
              <CardTitle>Approved mapping profiles ({savedProfiles.length})</CardTitle>
              <ul className="divide-y divide-border text-sm">
                {savedProfiles.map((p) => (
                  <li key={p.id} className="flex items-center justify-between gap-4 py-2">
                    <div>
                      <p className="font-medium">{p.name}</p>
                      <p className="text-xs text-muted-foreground">
                        Layout <span className="font-mono">{p.layout_key.slice(0, 10)}</span> ·{" "}
                        {Object.values(p.mapping).join(", ")}
                      </p>
                    </div>
                    <StatusPill tone="ok">Auto-applied</StatusPill>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      )}

      {tab === "cleaning" && (
        <Card>
          <CardTitle>Cleaning &amp; normalization log</CardTitle>
          {cleaning.isError ? (
            <ErrorState title="Could not load cleaning log" message={cleaning.error.message} onRetry={() => cleaning.refetch()} />
          ) : !cleaning.data ? (
            <LoadingState />
          ) : cleaning.data.length === 0 ? (
            <EmptyState title="No cleaning changes recorded" description="Run processing after approving a layout to see every logged transformation." />
          ) : (
            <div className="max-h-[32rem] overflow-auto rounded-md border border-border">
              <table className="w-full text-left text-xs">
                <thead className="bg-muted text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2">Source</th>
                    <th className="px-3 py-2">Field</th>
                    <th className="px-3 py-2">Raw</th>
                    <th className="px-3 py-2">Cleaned</th>
                    <th className="px-3 py-2">Rule</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {cleaning.data.map((c) => (
                    <tr key={c.id}>
                      <td className="whitespace-nowrap px-3 py-1.5 text-muted-foreground">
                        {c.source_file} : {c.source_row}
                      </td>
                      <td className="px-3 py-1.5 font-medium">{c.field}</td>
                      <td className="px-3 py-1.5 font-mono text-muted-foreground">{c.raw_value ?? "·"}</td>
                      <td className="px-3 py-1.5 font-mono">{c.cleaned_value ?? "null"}</td>
                      <td className="px-3 py-1.5 font-mono text-muted-foreground">{c.rule}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {tab === "issues" && (
        <Card>
          <CardTitle>Data-quality issues</CardTitle>
          {issues.isError ? (
            <ErrorState title="Could not load quality issues" message={issues.error.message} onRetry={() => issues.refetch()} />
          ) : !issues.data ? (
            <LoadingState />
          ) : issues.data.length === 0 ? (
            <EmptyState title="No data-quality issues" description="All processed records passed validation cleanly." />
          ) : (
            <div className="max-h-[32rem] overflow-auto rounded-md border border-border">
              <table className="w-full text-left text-xs">
                <thead className="bg-muted text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2">Severity</th>
                    <th className="px-3 py-2">Code</th>
                    <th className="px-3 py-2">Source</th>
                    <th className="px-3 py-2">Message</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {issues.data.map((iss) => (
                    <tr key={iss.id}>
                      <td className="px-3 py-1.5">
                        <StatusPill tone={iss.severity === "error" ? "error" : iss.severity === "warning" ? "warn" : "neutral"}>
                          {iss.severity}
                        </StatusPill>
                      </td>
                      <td className="whitespace-nowrap px-3 py-1.5 font-mono">{iss.code}</td>
                      <td className="whitespace-nowrap px-3 py-1.5 text-muted-foreground">
                        {iss.source_file} : {iss.source_row}
                      </td>
                      <td className="px-3 py-1.5">{iss.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
