import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn() }));

import { invoke } from "@tauri-apps/api/core";
import { resetConnection } from "@/services/backend";

const READY = { state: "ready", baseUrl: "http://127.0.0.1:5555", token: "x".repeat(64) };

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("M3 Data Processing and KPI Analytics UI", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    resetConnection();
    vi.unstubAllGlobals();
    vi.mocked(invoke).mockReset();
    vi.mocked(invoke).mockResolvedValue(READY);
  });

  it("reviews and approves a pending mapping, and switches to cleaning log and quality issues tabs", async () => {
    let approved = false;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        const method = init?.method ?? "GET";
        if (url.endsWith("/health")) {
          return new Response(JSON.stringify({ status: "ok", version: "0.1.0", uptime_seconds: 1, database: { ok: true, journal_mode: "wal", schema_version: 3 } }));
        }
        if (url.endsWith("/processing/reviews")) {
          return new Response(
            JSON.stringify({
              canonical_fields: ["employee_id", "employee_name", "target", "actual"],
              reviews: approved
                ? []
                : [
                    {
                      id: 1,
                      import_id: 1,
                      source_file: "kpi_q1.csv",
                      source_table: "kpi_q1",
                      layout_key: "abc1234567890",
                      header_row: 0,
                      headers: ["Emp ID", "Actual"],
                      suggested_mapping: { "0": "employee_id", "1": "actual" },
                      confidences: { "0": 0.99, "1": 0.98 },
                      sample_rows: [["E1001", "95"]],
                      status: "needs_review",
                      reason: "",
                    },
                  ],
              profiles: approved
                ? [{ id: 1, layout_key: "abc1234567890", name: "kpi_q1.csv / kpi_q1", header_row: 0, headers: ["Emp ID", "Actual"], mapping: { "0": "employee_id", "1": "actual" }, approved: true, updated_at: "2026-11-29T10:00:00Z" }]
                : [],
            }),
          );
        }
        if (url.includes("/processing/reviews/1/approve") && method === "POST") {
          approved = true;
          return new Response(JSON.stringify({ files_scanned: 1, documents_processed: 1, records_total: 10, records_valid: 9, records_flagged: 1, records_rejected: 0, reviews_pending: 0, cleaning_changes: 2, quality_issues: 1 }));
        }
        if (url.includes("/processing/cleaning-log")) {
          return new Response(JSON.stringify([{ id: 1, source_file: "kpi_q1.csv", source_table: "kpi_q1", source_row: 2, field: "employee_id", raw_value: "e1003 ", cleaned_value: "E1003", rule: "trim_whitespace+uppercase_id" }]));
        }
        if (url.includes("/processing/issues")) {
          return new Response(JSON.stringify([{ id: 1, source_file: "kpi_q1.csv", source_table: "kpi_q1", source_row: 4, severity: "warning", code: "ZERO_TARGET", field: "target", raw_value: "0", message: "Target is 0" }]));
        }
        return new Response("{}", { status: 200 });
      }),
    );

    renderAt("/processing");
    expect(await screen.findByText(/kpi_q1\.csv/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Approve & save profile/ }));
    expect(await screen.findByText("Auto-applied")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: /Cleaning log/ }));
    expect(await screen.findByText("trim_whitespace+uppercase_id")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: /Quality issues/ }));
    expect(await screen.findByText("ZERO_TARGET")).toBeInTheDocument();
  });

  it("renders KPI analytics summaries, lineage, Div/0 flag, and saves a custom formula", async () => {
    const saved: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        const method = init?.method ?? "GET";
        if (url.endsWith("/health")) {
          return new Response(JSON.stringify({ status: "ok", version: "0.1.0", uptime_seconds: 1, database: { ok: true, journal_mode: "wal", schema_version: 3 } }));
        }
        if (url.endsWith("/analytics/summary")) {
          return new Response(
            JSON.stringify({
              total_records: 2,
              valid_records: 1,
              flagged_records: 1,
              rejected_records: 0,
              distinct_employees: 2,
              distinct_departments: 1,
              avg_achievement_pct: 95,
              by_department: [{ key: "Sales", label: "Sales", records: 2, avg_achievement_pct: 95, total_target: 100, total_actual: 145, flagged_or_rejected: 1 }],
              by_employee: [{ key: "E1001", label: "E1001 · Asha Testperson", records: 1, avg_achievement_pct: 95, total_target: 100, total_actual: 95, flagged_or_rejected: 0 }],
              by_kpi: [],
            }),
          );
        }
        if (url.includes("/analytics/records")) {
          return new Response(
            JSON.stringify([
              { id: 1, import_id: 1, source_file: "q1.csv", source_table: "q1", source_row: 2, employee_id: "E1001", employee_name: "Asha Testperson", canonical_employee_key: "E1001", department: "Sales", period: "2026-01", kpi_name: "Revenue", target: 100, actual: 95, unit: null, status: "valid", rejection_reason: null, kpi_values: { achievement_pct: { value: 95, status: "ok", note: null } } },
              { id: 2, import_id: 1, source_file: "q1.csv", source_table: "q1", source_row: 3, employee_id: "E1002", employee_name: "Ravi Sampleton", canonical_employee_key: "E1002", department: "Sales", period: "2026-01", kpi_name: "Revenue", target: 0, actual: 50, unit: null, status: "flagged", rejection_reason: null, kpi_values: { achievement_pct: { value: null, status: "div_by_zero", note: "Division by zero" } } },
            ]),
          );
        }
        if (url.endsWith("/analytics/formulas") && method === "GET") {
          return new Response(JSON.stringify([{ key: "achievement_pct", label: "Achievement %", expression: "Actual / Target * 100", unit: "%", is_default: true, enabled: true }]));
        }
        if (url.endsWith("/analytics/formulas") && method === "POST") {
          const body = JSON.parse(String(init?.body));
          saved.push(body);
          return new Response(JSON.stringify({ ...body, unit: null, is_default: false, enabled: true }));
        }
        return new Response("{}", { status: 200 });
      }),
    );

    renderAt("/analytics");
    expect(await screen.findByText("Asha Testperson")).toBeInTheDocument();
    expect(screen.getByText("Div/0")).toBeInTheDocument();
    expect(screen.getByText("q1.csv : 2")).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Formula key"), "gap_abs");
    await userEvent.type(screen.getByLabelText("Formula label"), "Gap");
    await userEvent.type(screen.getByLabelText("Formula expression"), "abs(Actual - Target)");
    await userEvent.click(screen.getByRole("button", { name: /Save formula/ }));
    await waitFor(() => expect(saved.length).toBe(1));
  });
});
