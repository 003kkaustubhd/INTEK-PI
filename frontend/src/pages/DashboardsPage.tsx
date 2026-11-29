import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, FileCode2, FolderOpen, RotateCcw, User, X } from "lucide-react";
import { Link } from "react-router-dom";
import { PlotlyChart } from "@/components/charts/PlotlyChart";
import { Button } from "@/components/common/Button";
import { Card } from "@/components/common/Card";
import { ExportToDropdown } from "@/components/common/ExportToDropdown";
import { EmptyState, ErrorState, LoadingState } from "@/components/common/States";
import {
  exportStandaloneHtmlDashboard,
  fetchDashboardCsvBlob,
  fetchDashboardOverview,
  fetchEmployeeDrilldown,
  type ReportHistory,
} from "@/services/api";
import { openReportFolder } from "@/services/backend";
import { useDashboardFilterStore } from "@/stores/dashboardFilterStore";
import { resolveDark, useThemeStore } from "@/stores/themeStore";
import { useToastStore } from "@/stores/toastStore";

function fmt(v: number | null | undefined, suffix = ""): string {
  if (v === null || v === undefined) return "—";
  return `${v.toLocaleString(undefined, { maximumFractionDigits: 2 })}${suffix}`;
}

function useIsDark(): boolean {
  const mode = useThemeStore((s) => s.mode);
  const [dark, setDark] = useState(() => resolveDark(mode));

  useEffect(() => {
    setDark(resolveDark(mode));
    if (mode !== "system" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => setDark(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [mode]);

  return dark;
}

export function DashboardsPage() {
  const dark = useIsDark();
  const pushToast = useToastStore((s) => s.push);
  const [lastHtmlExport, setLastHtmlExport] = useState<ReportHistory | null>(null);

  const {
    period,
    department,
    employee,
    kpiName,
    drilldownEmployeeKey,
    setPeriod,
    setDepartment,
    setEmployee,
    setKpiName,
    setDrilldownEmployeeKey,
    resetFilters,
  } = useDashboardFilterStore();

  const activeFilters = useMemo(
    () => ({
      period: period || undefined,
      department: department || undefined,
      employee: employee || undefined,
      kpi_name: kpiName || undefined,
    }),
    [period, department, employee, kpiName],
  );

  const hasActiveFilters = Boolean(period || department || employee || kpiName);

  const overviewQuery = useQuery({
    queryKey: ["dashboard-overview", activeFilters],
    queryFn: () => fetchDashboardOverview(activeFilters),
  });

  const effectiveDrilldownKey = drilldownEmployeeKey ?? (employee || null);

  const drilldownQuery = useQuery({
    queryKey: ["dashboard-drilldown", effectiveDrilldownKey, period, department, kpiName],
    queryFn: () =>
      fetchEmployeeDrilldown(effectiveDrilldownKey!, {
        period: period || undefined,
        department: department || undefined,
        kpi_name: kpiName || undefined,
      }),
    enabled: Boolean(effectiveDrilldownKey),
  });

  const csvMutation = useMutation({
    mutationFn: () => fetchDashboardCsvBlob(activeFilters),
    onSuccess: (blob) => {
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "kpi_dashboard_summary.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      pushToast({ variant: "success", title: "Dashboard CSV exported" });
    },
    onError: (err) => pushToast({ variant: "error", title: "CSV export failed", description: err.message }),
  });

  const htmlMutation = useMutation({
    mutationFn: () =>
      exportStandaloneHtmlDashboard({
        period: period || null,
        department: department || null,
        employee: employee || null,
        kpi_name: kpiName || null,
        title: "INTEK-PI — Interactive Dashboard",
        theme: dark ? "dark" : "light",
      }),
    onSuccess: (item) => {
      setLastHtmlExport(item);
      pushToast({
        variant: "success",
        title: "Standalone interactive HTML exported",
        description: `Saved to reports folder (${(item.size_bytes / 1024).toFixed(0)} KB, 100% offline).`,
      });
    },
    onError: (err) => pushToast({ variant: "error", title: "HTML export failed", description: err.message }),
  });

  if (overviewQuery.isLoading) return <LoadingState label="Aggregating KPI dashboard…" />;
  if (overviewQuery.isError) {
    return (
      <ErrorState
        title="Could not load dashboard"
        message={overviewQuery.error.message}
        onRetry={() => void overviewQuery.refetch()}
      />
    );
  }

  const data = overviewQuery.data;
  if (!data || (data.kpis.total_records === 0 && !hasActiveFilters)) {
    return (
      <div className="space-y-4">
        <h1 className="text-lg font-semibold">Dashboards</h1>
        <EmptyState
          title="No processed KPI data yet"
          description="Import documents and run Data Processing first to unlock offline interactive dashboards."
        />
        <div className="flex justify-center">
          <Link to="/processing">
            <Button>Go to Data Processing</Button>
          </Link>
        </div>
      </div>
    );
  }

  const k = data.kpis;
  const opts = data.filter_options;

  // Chart datasets
  const tva = data.target_vs_actual;
  const depts = data.department_comparison;
  const mt = data.monthly_trends;
  const qc = data.quarterly_comparison;
  const rankedRev = [...data.employee_rankings.items].reverse();
  const dist = data.performance_distribution;
  const hm = data.heatmap;

  return (
    <div className="space-y-5">
      {/* Header & Export Actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">Dashboards</h1>
          <p className="text-xs text-muted-foreground">
            Offline interactive analytics · Pre-aggregated on backend · Click any employee bar to drill down
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <ExportToDropdown />
          <Button
            variant="outline"
            size="sm"
            onClick={() => csvMutation.mutate()}
            disabled={csvMutation.isPending || k.total_records === 0}
          >
            <Download className="h-3.5 w-3.5" />
            Export CSV
          </Button>
          <Button
            size="sm"
            onClick={() => htmlMutation.mutate()}
            disabled={htmlMutation.isPending || k.total_records === 0}
          >
            <FileCode2 className="h-3.5 w-3.5" />
            {htmlMutation.isPending ? "Exporting…" : "Export Standalone HTML"}
          </Button>
          {lastHtmlExport && (
            <Button
              variant="outline"
              size="sm"
              onClick={() =>
                void openReportFolder(lastHtmlExport.output_path).catch((err: Error) =>
                  pushToast({ variant: "error", title: "Could not open folder", description: err.message }),
                )
              }
            >
              <FolderOpen className="h-3.5 w-3.5" />
              Open HTML Folder
            </Button>
          )}
        </div>
      </div>

      {/* Session-Persisted Filter Bar */}
      <Card className="flex flex-wrap items-end gap-3" data-testid="dashboard-filters">
        <label className="flex flex-col gap-1 text-xs">
          <span className="font-medium text-muted-foreground">Period</span>
          <select
            aria-label="Period filter"
            value={period}
            onChange={(e) => setPeriod(e.target.value)}
            className="h-8 min-w-[130px] rounded-md border border-border bg-background px-2 text-xs text-foreground"
          >
            <option value="">All periods</option>
            {opts.periods.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col gap-1 text-xs">
          <span className="font-medium text-muted-foreground">Department</span>
          <select
            aria-label="Department filter"
            value={department}
            onChange={(e) => setDepartment(e.target.value)}
            className="h-8 min-w-[150px] rounded-md border border-border bg-background px-2 text-xs text-foreground"
          >
            <option value="">All departments</option>
            {opts.departments.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col gap-1 text-xs">
          <span className="font-medium text-muted-foreground">Employee</span>
          <select
            aria-label="Employee filter"
            value={employee}
            onChange={(e) => setEmployee(e.target.value)}
            className="h-8 min-w-[180px] rounded-md border border-border bg-background px-2 text-xs text-foreground"
          >
            <option value="">All employees</option>
            {opts.employees.map((emp) => (
              <option key={emp.key} value={emp.key}>
                {emp.label}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col gap-1 text-xs">
          <span className="font-medium text-muted-foreground">KPI</span>
          <select
            aria-label="KPI filter"
            value={kpiName}
            onChange={(e) => setKpiName(e.target.value)}
            className="h-8 min-w-[160px] rounded-md border border-border bg-background px-2 text-xs text-foreground"
          >
            <option value="">All KPIs</option>
            {opts.kpis.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>

        {hasActiveFilters && (
          <Button variant="ghost" size="sm" onClick={resetFilters}>
            <RotateCcw className="h-3.5 w-3.5" />
            Reset
          </Button>
        )}
      </Card>

      {/* KPI Summary Cards */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5" data-testid="kpi-cards">
        <Card>
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Avg Achievement</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums">{fmt(k.avg_achievement_pct, "%")}</p>
          <p className="text-xs text-muted-foreground">Median: {fmt(k.median_achievement_pct, "%")}</p>
        </Card>
        <Card>
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Target Hit Rate</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums">{fmt(k.target_hit_rate_pct, "%")}</p>
          <p className="text-xs text-muted-foreground">Records at &ge; 100%</p>
        </Card>
        <Card>
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Total Actual</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums">{fmt(k.total_actual)}</p>
          <p className="text-xs text-muted-foreground">Target: {fmt(k.total_target)}</p>
        </Card>
        <Card>
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Total Variance</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums">{fmt(k.total_variance)}</p>
          <p className="text-xs text-muted-foreground">
            {k.valid_records} valid · {k.flagged_records} flagged
          </p>
        </Card>
        <Card>
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Scope</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums">{k.distinct_employees}</p>
          <p className="text-xs text-muted-foreground">
            {k.distinct_departments} depts · {k.distinct_kpis} KPIs
          </p>
        </Card>
      </div>

      {/* Main Chart Grid */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <PlotlyChart
          testId="chart-target-vs-actual"
          title="Target vs Actual by KPI"
          subtitle="Aggregated target and actual totals per KPI"
          dark={dark}
          empty={tva.labels.length === 0}
          exportFilename="target_vs_actual"
          data={[
            { type: "bar", name: "Target", x: tva.labels, y: tva.targets, marker: { color: "#94a3b8" } },
            { type: "bar", name: "Actual", x: tva.labels, y: tva.actuals, marker: { color: "#2563eb" } },
          ]}
          layout={{ barmode: "group" }}
        />

        <PlotlyChart
          testId="chart-department-comparison"
          title="Department Comparison"
          subtitle="Average achievement % by department (green >= 100%, amber 80-99%, red < 80%)"
          dark={dark}
          empty={depts.length === 0}
          exportFilename="department_comparison"
          data={[
            {
              type: "bar",
              name: "Avg Achievement %",
              x: depts.map((d) => d.department),
              y: depts.map((d) => d.avg_achievement_pct),
              marker: {
                color: depts.map((d) =>
                  (d.avg_achievement_pct ?? 0) >= 100
                    ? "#16a34a"
                    : (d.avg_achievement_pct ?? 0) >= 80
                      ? "#d97706"
                      : "#dc2626",
                ),
              },
            },
          ]}
          layout={{ yaxis: { title: "Achievement %" } }}
        />

        <PlotlyChart
          testId="chart-monthly-trends"
          title="Monthly Trends"
          subtitle="Average achievement % over time"
          dark={dark}
          empty={mt.months.length === 0}
          exportFilename="monthly_trends"
          data={[
            {
              type: "scatter",
              mode: "lines+markers",
              name: "Avg Achievement %",
              x: mt.months,
              y: mt.avg_achievement,
              line: { color: "#2563eb", width: 2.5 },
              marker: { size: 7 },
            },
          ]}
          layout={{ yaxis: { title: "Achievement %" } }}
        />

        <PlotlyChart
          testId="chart-quarterly-comparison"
          title="Quarterly Comparison"
          subtitle="Target vs actual aggregated by calendar quarter"
          dark={dark}
          empty={qc.quarters.length === 0}
          exportFilename="quarterly_comparison"
          data={[
            { type: "bar", name: "Target", x: qc.quarters, y: qc.total_target, marker: { color: "#94a3b8" } },
            { type: "bar", name: "Actual", x: qc.quarters, y: qc.total_actual, marker: { color: "#0ea5e9" } },
          ]}
          layout={{ barmode: "group" }}
        />

        <PlotlyChart
          testId="chart-employee-rankings"
          title={`Employee Rankings (${data.employee_rankings.items.length} of ${data.employee_rankings.total_employees})`}
          subtitle="Click a bar or choose an employee below to open the drill-down view"
          dark={dark}
          height={Math.max(280, Math.min(460, rankedRev.length * 26 + 60))}
          empty={rankedRev.length === 0}
          exportFilename="employee_rankings"
          data={[
            {
              type: "bar",
              orientation: "h",
              name: "Avg Achievement %",
              y: rankedRev.map((e) => e.label),
              x: rankedRev.map((e) => e.avg_achievement_pct),
              customdata: rankedRev.map((e) => e.key),
              marker: { color: "#6366f1" },
            },
          ]}
          layout={{ margin: { t: 14, r: 20, b: 36, l: 160 }, xaxis: { title: "Avg Achievement %" } }}
          onPointClick={(pt) => {
            if (typeof pt.customdata === "string") setDrilldownEmployeeKey(pt.customdata);
          }}
        />

        <PlotlyChart
          testId="chart-performance-distribution"
          title="Performance Distribution"
          subtitle={
            dist.total_scored > 0
              ? `${dist.total_scored} scored · Min ${fmt(dist.min_val, "%")} · Median ${fmt(dist.median_val, "%")} · Max ${fmt(dist.max_val, "%")}`
              : "Distribution of achievement % across scored records"
          }
          dark={dark}
          empty={dist.total_scored === 0}
          exportFilename="performance_distribution"
          data={[
            {
              type: "bar",
              name: "Records",
              x: dist.bin_labels,
              y: dist.counts,
              marker: { color: "#8b5cf6" },
            },
          ]}
          layout={{ yaxis: { title: "Record Count" } }}
        />

        <PlotlyChart
          testId="chart-heatmap"
          title="Department × KPI Achievement Heatmap (%)"
          subtitle="Average achievement % across departments and KPIs"
          dark={dark}
          className="xl:col-span-2"
          height={Math.max(280, hm.y_labels.length * 44 + 100)}
          empty={hm.x_labels.length === 0 || hm.y_labels.length === 0}
          exportFilename="department_kpi_heatmap"
          data={[
            {
              type: "heatmap",
              x: hm.x_labels,
              y: hm.y_labels,
              z: hm.z,
              colorscale: [
                [0, "#dc2626"],
                [0.5, "#f59e0b"],
                [1, "#16a34a"],
              ],
              zmin: 60,
              zmax: 120,
              hoverongaps: false,
            },
          ]}
          layout={{ margin: { t: 18, r: 24, b: 64, l: 130 } }}
        />
      </div>

      {/* Employee Drill-Down Section */}
      <Card className="space-y-4" data-testid="employee-drilldown-section">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <User className="h-4 w-4 text-muted-foreground" />
            <div>
              <h2 className="text-sm font-semibold">Employee Drill-Down</h2>
              <p className="text-xs text-muted-foreground">
                Inspect individual monthly trend, KPI breakdown, and source-file lineage
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <select
              aria-label="Inspect employee"
              value={effectiveDrilldownKey ?? ""}
              onChange={(e) => setDrilldownEmployeeKey(e.target.value || null)}
              className="h-8 min-w-[200px] rounded-md border border-border bg-background px-2 text-xs text-foreground"
            >
              <option value="">Select an employee…</option>
              {opts.employees.map((emp) => (
                <option key={emp.key} value={emp.key}>
                  {emp.label}
                </option>
              ))}
            </select>
            {drilldownEmployeeKey && (
              <Button variant="ghost" size="sm" onClick={() => setDrilldownEmployeeKey(null)}>
                <X className="h-3.5 w-3.5" />
                Close
              </Button>
            )}
          </div>
        </div>

        {!effectiveDrilldownKey ? (
          <p className="text-xs text-muted-foreground">
            Click any bar in <strong>Employee Rankings</strong> or choose an employee above to view their detailed breakdown.
          </p>
        ) : drilldownQuery.isLoading ? (
          <LoadingState label="Loading employee drill-down…" />
        ) : drilldownQuery.isError ? (
          <ErrorState
            title="Could not load employee details"
            message={drilldownQuery.error.message}
            onRetry={() => void drilldownQuery.refetch()}
          />
        ) : drilldownQuery.data ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-md border border-border p-3">
                <p className="text-[11px] uppercase text-muted-foreground">Employee</p>
                <p className="mt-0.5 text-sm font-semibold">{drilldownQuery.data.employee_name}</p>
                <p className="text-xs text-muted-foreground">
                  {drilldownQuery.data.employee_id ?? drilldownQuery.data.employee_key} · {drilldownQuery.data.department}
                </p>
              </div>
              <div className="rounded-md border border-border p-3">
                <p className="text-[11px] uppercase text-muted-foreground">Avg Achievement</p>
                <p className="mt-0.5 text-lg font-semibold tabular-nums">
                  {fmt(drilldownQuery.data.summary.avg_achievement_pct, "%")}
                </p>
              </div>
              <div className="rounded-md border border-border p-3">
                <p className="text-[11px] uppercase text-muted-foreground">Actual / Target</p>
                <p className="mt-0.5 text-sm font-semibold tabular-nums">
                  {fmt(drilldownQuery.data.summary.total_actual)} / {fmt(drilldownQuery.data.summary.total_target)}
                </p>
              </div>
              <div className="rounded-md border border-border p-3">
                <p className="text-[11px] uppercase text-muted-foreground">Records</p>
                <p className="mt-0.5 text-sm font-semibold tabular-nums">
                  {drilldownQuery.data.summary.valid} valid · {drilldownQuery.data.summary.flagged} flagged
                </p>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <PlotlyChart
                testId="chart-drilldown-trend"
                title={`${drilldownQuery.data.employee_name} — Monthly Trend`}
                dark={dark}
                height={240}
                empty={drilldownQuery.data.monthly_trend.months.length === 0}
                exportFilename={`employee_${drilldownQuery.data.employee_key}_trend`}
                data={[
                  {
                    type: "scatter",
                    mode: "lines+markers",
                    name: "Avg Achievement %",
                    x: drilldownQuery.data.monthly_trend.months,
                    y: drilldownQuery.data.monthly_trend.avg_achievement,
                    line: { color: "#10b981", width: 2.5 },
                  },
                ]}
              />
              <PlotlyChart
                testId="chart-drilldown-kpis"
                title={`${drilldownQuery.data.employee_name} — By KPI`}
                dark={dark}
                height={240}
                empty={drilldownQuery.data.by_kpi.length === 0}
                exportFilename={`employee_${drilldownQuery.data.employee_key}_kpis`}
                data={[
                  {
                    type: "bar",
                    name: "Target",
                    x: drilldownQuery.data.by_kpi.map((b) => b.kpi_name),
                    y: drilldownQuery.data.by_kpi.map((b) => b.total_target),
                    marker: { color: "#94a3b8" },
                  },
                  {
                    type: "bar",
                    name: "Actual",
                    x: drilldownQuery.data.by_kpi.map((b) => b.kpi_name),
                    y: drilldownQuery.data.by_kpi.map((b) => b.total_actual),
                    marker: { color: "#2563eb" },
                  },
                ]}
                layout={{ barmode: "group" }}
              />
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border text-muted-foreground">
                  <tr>
                    <th className="py-1.5 pr-3">Period</th>
                    <th className="py-1.5 pr-3">KPI</th>
                    <th className="py-1.5 pr-3 text-right">Target</th>
                    <th className="py-1.5 pr-3 text-right">Actual</th>
                    <th className="py-1.5 pr-3 text-right">Achievement %</th>
                    <th className="py-1.5 pr-3">Status</th>
                    <th className="py-1.5">Source</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {drilldownQuery.data.records.map((rec, idx) => (
                    <tr key={`${rec.source_file}-${rec.source_row}-${idx}`}>
                      <td className="py-1.5 pr-3 tabular-nums">{rec.period ?? "—"}</td>
                      <td className="py-1.5 pr-3">{rec.kpi_name ?? "—"}</td>
                      <td className="py-1.5 pr-3 text-right tabular-nums">{fmt(rec.target)}</td>
                      <td className="py-1.5 pr-3 text-right tabular-nums">{fmt(rec.actual)}</td>
                      <td className="py-1.5 pr-3 text-right tabular-nums">{fmt(rec.achievement_pct, "%")}</td>
                      <td className="py-1.5 pr-3">{rec.status}</td>
                      <td className="py-1.5 text-muted-foreground">
                        {rec.source_file}:{rec.source_row}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}
      </Card>
    </div>
  );
}
