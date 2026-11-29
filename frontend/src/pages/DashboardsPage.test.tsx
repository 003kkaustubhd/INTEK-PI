import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DashboardsPage } from "@/pages/DashboardsPage";
import { resetConnection } from "@/services/backend";
import { useDashboardFilterStore } from "@/stores/dashboardFilterStore";
import { useThemeStore } from "@/stores/themeStore";

const plotlyReact = vi.fn().mockResolvedValue({});
const plotlyToImage = vi.fn().mockResolvedValue("data:image/png;base64,AAAA");

vi.mock("plotly.js-cartesian-dist-min", () => ({
  default: {
    react: (...args: unknown[]) => plotlyReact(...args),
    purge: vi.fn(),
    toImage: (...args: unknown[]) => plotlyToImage(...args),
    Plots: { resize: vi.fn() },
  },
}));

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
import { invoke } from "@tauri-apps/api/core";

const READY = { state: "ready", baseUrl: "http://127.0.0.1:5555", token: "t".repeat(64) } as const;

const OVERVIEW_DATA = {
  filters: { period: null, department: null, employee: null, kpi_name: null },
  filter_options: {
    periods: ["2026-01", "2026-02", "2026-Q1"],
    departments: ["Sales", "Support"],
    employees: [
      { key: "E1001", label: "E1001 · Asha Testperson" },
      { key: "E1002", label: "E1002 · Ben Sample" },
    ],
    kpis: ["Revenue", "CSAT"],
  },
  kpis: {
    total_records: 8,
    valid_records: 7,
    flagged_records: 1,
    rejected_records: 0,
    distinct_employees: 2,
    distinct_departments: 2,
    distinct_kpis: 2,
    total_target: 800,
    total_actual: 840,
    total_variance: 40,
    avg_achievement_pct: 105.0,
    median_achievement_pct: 104.0,
    target_hit_rate_pct: 75.0,
  },
  target_vs_actual: { labels: ["CSAT", "Revenue"], targets: [400, 400], actuals: [410, 430], avg_achievement: [102.5, 107.5] },
  employee_rankings: {
    total_employees: 2,
    items: [
      { key: "E1001", label: "E1001 · Asha Testperson", department: "Sales", records: 4, total_target: 400, total_actual: 430, avg_achievement_pct: 107.5, flagged: 0 },
      { key: "E1002", label: "E1002 · Ben Sample", department: "Support", records: 4, total_target: 400, total_actual: 410, avg_achievement_pct: 102.5, flagged: 1 },
    ],
  },
  department_comparison: [
    { department: "Sales", employees: 1, records: 4, total_target: 400, total_actual: 430, total_variance: 30, avg_achievement_pct: 107.5, flagged: 0 },
    { department: "Support", employees: 1, records: 4, total_target: 400, total_actual: 410, total_variance: 10, avg_achievement_pct: 102.5, flagged: 1 },
  ],
  monthly_trends: { months: ["2026-01", "2026-02"], records: [4, 4], total_target: [400, 400], total_actual: [415, 425], avg_achievement: [103.8, 106.2] },
  quarterly_comparison: { quarters: ["2026-Q1"], records: [8], total_target: [800], total_actual: [840], avg_achievement: [105.0] },
  heatmap: { x_labels: ["CSAT", "Revenue"], y_labels: ["Sales", "Support"], z: [[105, 110], [100, 105]], counts: [[2, 2], [2, 2]] },
  performance_distribution: {
    bin_labels: ["< 60%", "60–70%", "70–80%", "80–90%", "90–100%", "100–110%", "110–120%", "120%+"],
    counts: [0, 0, 0, 0, 2, 4, 2, 0],
    min_val: 95,
    max_val: 115,
    mean_val: 105,
    median_val: 104,
    total_scored: 8,
  },
};

const DRILLDOWN_DATA = {
  employee_key: "E1001",
  employee_id: "E1001",
  employee_name: "Asha Testperson",
  department: "Sales",
  summary: { records: 4, valid: 4, flagged: 0, rejected: 0, total_target: 400, total_actual: 430, total_variance: 30, avg_achievement_pct: 107.5 },
  monthly_trend: { months: ["2026-01", "2026-02"], total_target: [200, 200], total_actual: [210, 220], avg_achievement: [105, 110] },
  by_kpi: [{ kpi_name: "Revenue", records: 4, total_target: 400, total_actual: 430, avg_achievement_pct: 107.5 }],
  records: [
    { period: "2026-01", kpi_name: "Revenue", department: "Sales", target: 100, actual: 105, unit: "USD", achievement_pct: 105, variance: 5, status: "valid", source_file: "kpi_q1.csv", source_row: 2 },
  ],
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <DashboardsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("DashboardsPage (M5)", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    resetConnection();
    sessionStorage.clear();
    useDashboardFilterStore.getState().resetFilters();
    useThemeStore.getState().setMode("light");
    plotlyReact.mockClear();
    plotlyToImage.mockClear();
    vi.mocked(invoke).mockReset();
    vi.mocked(invoke).mockImplementation(async (cmd) => {
      if (cmd === "get_backend_info") return READY;
      return undefined;
    });
  });

  it("renders all KPI cards and 7 charts offline, supports filters persisted in sessionStorage, dark mode, drill-down, and standalone HTML export", async () => {
    const requestedUrls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        requestedUrls.push(url);
        if (url.includes("/api/v1/dashboards/overview")) {
          return new Response(JSON.stringify(OVERVIEW_DATA), { status: 200 });
        }
        if (url.includes("/api/v1/dashboards/employee/E1001")) {
          return new Response(JSON.stringify(DRILLDOWN_DATA), { status: 200 });
        }
        if (url.includes("/api/v1/dashboards/export-html") && init?.method === "POST") {
          return new Response(
            JSON.stringify({
              id: 9,
              template_id: null,
              template_name: "Interactive HTML Dashboard",
              format: "html",
              title: "KPI Intelligence — Interactive Dashboard",
              output_path: "C:/data/reports/kpi_dashboard_1.html",
              sha256: "a".repeat(64),
              size_bytes: 1450000,
              record_count: 8,
              inputs: ["kpi_q1.csv"],
              created_at: "2026-11-29T12:00:00Z",
            }),
            { status: 200 },
          );
        }
        return new Response("not found", { status: 404 });
      }),
    );

    renderPage();

    // KPI cards & all 7 charts render
    expect(await screen.findByTestId("kpi-cards")).toBeInTheDocument();
    expect(screen.getByText("105%")).toBeInTheDocument();
    expect(screen.getByTestId("chart-target-vs-actual")).toBeInTheDocument();
    expect(screen.getByTestId("chart-department-comparison")).toBeInTheDocument();
    expect(screen.getByTestId("chart-monthly-trends")).toBeInTheDocument();
    expect(screen.getByTestId("chart-quarterly-comparison")).toBeInTheDocument();
    expect(screen.getByTestId("chart-employee-rankings")).toBeInTheDocument();
    expect(screen.getByTestId("chart-performance-distribution")).toBeInTheDocument();
    expect(screen.getByTestId("chart-heatmap")).toBeInTheDocument();

    await waitFor(() => expect(plotlyReact.mock.calls.length).toBeGreaterThanOrEqual(7));

    // Apply department filter -> triggers filtered backend request and persists in sessionStorage
    await userEvent.selectOptions(screen.getByLabelText("Department filter"), "Sales");
    await waitFor(() =>
      expect(requestedUrls.some((u) => u.includes("/api/v1/dashboards/overview?department=Sales"))).toBe(true),
    );
    expect(sessionStorage.getItem("kpi-dashboard-filters-session")).toContain("Sales");

    // Dark mode updates chart theme attribute
    act(() => {
      useThemeStore.getState().setMode("dark");
    });
    await waitFor(() => expect(screen.getByTestId("chart-heatmap")).toHaveAttribute("data-theme", "dark"));

    // Employee drill-down loads personal trend & lineage table
    await userEvent.selectOptions(screen.getByLabelText("Inspect employee"), "E1001");
    expect(await screen.findByText("kpi_q1.csv:2")).toBeInTheDocument();

    // Standalone offline HTML export
    await userEvent.click(screen.getByRole("button", { name: /Export Standalone HTML/ }));
    expect(await screen.findByRole("button", { name: /Open HTML Folder/ })).toBeInTheDocument();

    // Offline guarantee: every single fetch went exclusively to 127.0.0.1 loopback
    expect(requestedUrls.length).toBeGreaterThan(0);
    for (const u of requestedUrls) {
      expect(u.startsWith("http://127.0.0.1:")).toBe(true);
    }
  });
});
