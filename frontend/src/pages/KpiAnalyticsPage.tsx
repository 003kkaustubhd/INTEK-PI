import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { EmptyState, ErrorState, LoadingState, StatusPill } from "@/components/common/States";
import { useBackendReady } from "@/hooks/useBackend";
import {
  deleteFormula,
  fetchAnalyticsSummary,
  fetchFormulas,
  fetchKpiRecords,
  saveFormula,
  type KpiRecord,
} from "@/services/api";
import { toast } from "@/stores/toastStore";

function formatKpiCell(rec: KpiRecord, key: string, unit?: string | null) {
  const v = rec.kpi_values[key];
  if (!v) return "—";
  if (v.status === "ok" && v.value !== null) return `${v.value.toFixed(1)}${unit ? ` ${unit}` : ""}`;
  if (v.status === "div_by_zero") return "Div/0";
  if (v.status === "missing_input") return "Missing";
  return "Error";
}

export function KpiAnalyticsPage() {
  const { ready } = useBackendReady();
  const qc = useQueryClient();
  const [deptFilter, setDeptFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [fKey, setFKey] = useState("");
  const [fLabel, setFLabel] = useState("");
  const [fExpr, setFExpr] = useState("");

  const summary = useQuery({ queryKey: ["analytics-summary"], queryFn: fetchAnalyticsSummary, enabled: ready, retry: false });
  const records = useQuery({ queryKey: ["kpi-records"], queryFn: fetchKpiRecords, enabled: ready, retry: false });
  const formulas = useQuery({ queryKey: ["kpi-formulas"], queryFn: fetchFormulas, enabled: ready, retry: false });

  const upsert = useMutation({
    mutationFn: saveFormula,
    onSuccess: () => {
      setFKey("");
      setFLabel("");
      setFExpr("");
      void qc.invalidateQueries({ queryKey: ["kpi-formulas"] });
      void qc.invalidateQueries({ queryKey: ["kpi-records"] });
      void qc.invalidateQueries({ queryKey: ["analytics-summary"] });
      toast.success("Formula saved");
    },
    onError: (e) => toast.error("Invalid formula", e instanceof Error ? e.message : String(e)),
  });

  const removeFormula = useMutation({
    mutationFn: deleteFormula,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["kpi-formulas"] });
      toast.success("Formula deleted");
    },
    onError: (e) => toast.error("Could not delete formula", e instanceof Error ? e.message : String(e)),
  });

  function submitFormula(e: FormEvent) {
    e.preventDefault();
    if (!fKey.trim() || !fLabel.trim() || !fExpr.trim()) return;
    upsert.mutate({ key: fKey.trim(), label: fLabel.trim(), expression: fExpr.trim() });
  }

  const filteredRecords = (records.data ?? []).filter((r) => {
    if (deptFilter && (r.department ?? "") !== deptFilter) return false;
    if (statusFilter && r.status !== statusFilter) return false;
    return true;
  });

  const departments = Array.from(new Set((records.data ?? []).map((r) => r.department).filter((d): d is string => Boolean(d)))).sort();
  const activeFormulas = (formulas.data ?? []).filter((f) => f.enabled);

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      {summary.isError ? (
        <ErrorState title="Could not load KPI summary" message={summary.error.message} onRetry={() => summary.refetch()} />
      ) : !summary.data ? (
        <LoadingState />
      ) : summary.data.total_records === 0 ? (
        <EmptyState
          title="No KPI records yet"
          description="Import files in Document Manager, approve their column mappings in Data Processing, and run processing to see KPI analytics."
        />
      ) : (
        <>
          <section className="grid grid-cols-2 gap-4 lg:grid-cols-5" aria-label="KPI totals">
            {[
              ["Total records", summary.data.total_records],
              ["Valid", summary.data.valid_records],
              ["Flagged / Rejected", summary.data.flagged_records + summary.data.rejected_records],
              ["Employees", summary.data.distinct_employees],
              ["Avg Achievement %", summary.data.avg_achievement_pct !== null ? `${summary.data.avg_achievement_pct}%` : "—"],
            ].map(([label, val]) => (
              <Card key={String(label)}>
                <p className="text-sm text-muted-foreground">{label}</p>
                <p className="mt-1 text-2xl font-semibold tabular-nums">{val}</p>
              </Card>
            ))}
          </section>

          <section className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardTitle>Department summary</CardTitle>
              <div className="overflow-auto rounded-md border border-border">
                <table className="w-full text-left text-xs">
                  <thead className="bg-muted text-muted-foreground">
                    <tr>
                      <th className="px-3 py-2">Department</th>
                      <th className="px-3 py-2 text-right">Records</th>
                      <th className="px-3 py-2 text-right">Avg Ach %</th>
                      <th className="px-3 py-2 text-right">Issues</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {summary.data.by_department.map((g) => (
                      <tr key={g.key}>
                        <td className="px-3 py-1.5 font-medium">{g.label}</td>
                        <td className="px-3 py-1.5 text-right tabular-nums">{g.records}</td>
                        <td className="px-3 py-1.5 text-right tabular-nums">
                          {g.avg_achievement_pct !== null ? `${g.avg_achievement_pct}%` : "—"}
                        </td>
                        <td className="px-3 py-1.5 text-right tabular-nums">{g.flagged_or_rejected}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>

            <Card>
              <CardTitle>Employee summary</CardTitle>
              <div className="max-h-64 overflow-auto rounded-md border border-border">
                <table className="w-full text-left text-xs">
                  <thead className="bg-muted text-muted-foreground">
                    <tr>
                      <th className="px-3 py-2">Employee</th>
                      <th className="px-3 py-2 text-right">Records</th>
                      <th className="px-3 py-2 text-right">Avg Ach %</th>
                      <th className="px-3 py-2 text-right">Issues</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {summary.data.by_employee.map((g) => (
                      <tr key={g.key}>
                        <td className="px-3 py-1.5 font-medium">{g.label}</td>
                        <td className="px-3 py-1.5 text-right tabular-nums">{g.records}</td>
                        <td className="px-3 py-1.5 text-right tabular-nums">
                          {g.avg_achievement_pct !== null ? `${g.avg_achievement_pct}%` : "—"}
                        </td>
                        <td className="px-3 py-1.5 text-right tabular-nums">{g.flagged_or_rejected}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </section>

          <Card>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <CardTitle>Consolidated KPI records ({filteredRecords.length})</CardTitle>
              <div className="flex gap-2">
                <select
                  aria-label="Filter by department"
                  value={deptFilter}
                  onChange={(e) => setDeptFilter(e.target.value)}
                  className="h-8 rounded-md border border-border bg-background px-2 text-xs"
                >
                  <option value="">All departments</option>
                  {departments.map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filter by status"
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="h-8 rounded-md border border-border bg-background px-2 text-xs"
                >
                  <option value="">All statuses</option>
                  <option value="valid">Valid</option>
                  <option value="flagged">Flagged</option>
                  <option value="rejected">Rejected</option>
                </select>
              </div>
            </div>
            <div className="max-h-96 overflow-auto rounded-md border border-border">
              <table className="w-full text-left text-xs">
                <thead className="bg-muted text-muted-foreground">
                  <tr>
                    <th className="px-2 py-2">Emp ID</th>
                    <th className="px-2 py-2">Name</th>
                    <th className="px-2 py-2">Dept</th>
                    <th className="px-2 py-2">Period</th>
                    <th className="px-2 py-2">KPI</th>
                    <th className="px-2 py-2 text-right">Target</th>
                    <th className="px-2 py-2 text-right">Actual</th>
                    {activeFormulas.map((f) => (
                      <th key={f.key} className="px-2 py-2 text-right">
                        {f.label}
                      </th>
                    ))}
                    <th className="px-2 py-2">Status</th>
                    <th className="px-2 py-2">Source</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {filteredRecords.map((r) => (
                    <tr key={r.id}>
                      <td className="whitespace-nowrap px-2 py-1.5 font-mono">{r.employee_id ?? "·"}</td>
                      <td className="whitespace-nowrap px-2 py-1.5">{r.employee_name ?? "·"}</td>
                      <td className="whitespace-nowrap px-2 py-1.5">{r.department ?? "·"}</td>
                      <td className="whitespace-nowrap px-2 py-1.5 tabular-nums">{r.period ?? "·"}</td>
                      <td className="whitespace-nowrap px-2 py-1.5">{r.kpi_name ?? "·"}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{r.target ?? "·"}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{r.actual ?? "·"}</td>
                      {activeFormulas.map((f) => (
                        <td key={f.key} className="whitespace-nowrap px-2 py-1.5 text-right tabular-nums">
                          {formatKpiCell(r, f.key, f.unit)}
                        </td>
                      ))}
                      <td className="px-2 py-1.5">
                        <StatusPill tone={r.status === "valid" ? "ok" : r.status === "flagged" ? "warn" : "error"}>
                          {r.status}
                        </StatusPill>
                      </td>
                      <td className="whitespace-nowrap px-2 py-1.5 text-muted-foreground">
                        {r.source_file} : {r.source_row}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}

      <Card>
        <CardTitle>KPI formulas (safe AST evaluator)</CardTitle>
        {formulas.data && (
          <ul className="mb-4 divide-y divide-border text-sm">
            {formulas.data.map((f) => (
              <li key={f.key} className="flex items-center justify-between gap-4 py-2">
                <div>
                  <span className="font-medium">{f.label}</span>{" "}
                  <span className="font-mono text-xs text-muted-foreground">({f.key})</span>
                  <p className="font-mono text-xs text-muted-foreground">{f.expression}</p>
                </div>
                {f.is_default ? (
                  <StatusPill tone="neutral">Default</StatusPill>
                ) : (
                  <Button variant="ghost" size="icon" aria-label={`Delete ${f.key}`} onClick={() => removeFormula.mutate(f.key)}>
                    <Trash2 className="h-4 w-4" aria-hidden />
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
        <form onSubmit={submitFormula} className="grid gap-2 sm:grid-cols-4">
          <input
            aria-label="Formula key"
            placeholder="gap_abs"
            value={fKey}
            onChange={(e) => setFKey(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-3 text-sm"
          />
          <input
            aria-label="Formula label"
            placeholder="Absolute Gap"
            value={fLabel}
            onChange={(e) => setFLabel(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-3 text-sm"
          />
          <input
            aria-label="Formula expression"
            placeholder="abs(Actual - Target)"
            value={fExpr}
            onChange={(e) => setFExpr(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-3 font-mono text-sm"
          />
          <Button type="submit" disabled={upsert.isPending || !fKey.trim() || !fLabel.trim() || !fExpr.trim()}>
            <Plus className="h-4 w-4" aria-hidden /> Save formula
          </Button>
        </form>
      </Card>
    </div>
  );
}
