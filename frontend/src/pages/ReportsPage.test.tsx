import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn() }));

import { invoke } from "@tauri-apps/api/core";
import { resetConnection } from "@/services/backend";

const READY = { state: "ready", baseUrl: "http://127.0.0.1:5555", token: "x".repeat(64) };

function renderReports() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/reports"]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Reports page (M4)", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    resetConnection();
    vi.unstubAllGlobals();
    vi.mocked(invoke).mockReset();
    vi.mocked(invoke).mockImplementation(async (cmd: string) => (cmd === "get_backend_info" ? READY : undefined));
  });

  it("generates a report, previews metadata, opens folder via IPC, and deletes after confirmation", async () => {
    let history: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        const method = init?.method ?? "GET";
        if (url.endsWith("/health")) {
          return new Response(JSON.stringify({ status: "ok", version: "0.1.0", uptime_seconds: 1, database: { ok: true, journal_mode: "wal", schema_version: 4 } }));
        }
        if (url.endsWith("/reports/templates") && method === "GET") {
          return new Response(JSON.stringify([{ id: 1, name: "Standard KPI Report", title: "Employee KPI Report", branding_text: "KPI", sheets: ["Raw_Data"], kpi_filter: [], include_bom: true, is_default: true, updated_at: "2026-11-29T10:00:00Z" }]));
        }
        if (url.endsWith("/reports/history") && method === "GET") {
          return new Response(JSON.stringify(history));
        }
        if (url.endsWith("/reports/generate") && method === "POST") {
          const rec = {
            id: 10,
            template_id: 1,
            template_name: "Standard KPI Report",
            format: "xlsx",
            title: "Employee KPI Report",
            output_path: "C:\\AppData\\reports\\kpi_report.xlsx",
            sha256: "b".repeat(64),
            size_bytes: 12345,
            record_count: 22,
            inputs: ["kpi_q1_emp_id.csv"],
            created_at: "2026-11-29T10:00:00Z",
          };
          history = [rec];
          return new Response(JSON.stringify(rec));
        }
        if (url.endsWith("/reports/history/10") && method === "DELETE") {
          history = [];
          return new Response(null, { status: 204 });
        }
        return new Response("{}", { status: 200 });
      }),
    );

    renderReports();
    expect(await screen.findByText("No reports generated yet")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Generate Excel/ }));
    expect(await screen.findByText(/Report details: Employee KPI Report/)).toBeInTheDocument();
    expect(screen.getByText("kpi_q1_emp_id.csv")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Open folder for Employee KPI Report/ }));
    await waitFor(() =>
      expect(vi.mocked(invoke)).toHaveBeenCalledWith("open_report_folder", { path: "C:\\AppData\\reports\\kpi_report.xlsx" }),
    );

    await userEvent.click(screen.getByRole("button", { name: "Delete report 10" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("No reports generated yet")).toBeInTheDocument();
  });
});
