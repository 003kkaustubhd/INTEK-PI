import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AutomationPage } from "@/pages/AutomationPage";
import { resetConnection } from "@/services/backend";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
import { invoke } from "@tauri-apps/api/core";

const READY = { state: "ready", baseUrl: "http://127.0.0.1:5555", token: "a".repeat(64) } as const;

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AutomationPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("AutomationPage & Guided Recipe Wizard (M7)", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    resetConnection();
    vi.mocked(invoke).mockReset();
    vi.mocked(invoke).mockResolvedValue(READY);
  });

  it("renders worker health, runs the guided wizard end to end, triggers Run now, and shows Exceptions inbox", async () => {
    const recipes: Array<Record<string, unknown>> = [];
    const runs: Array<Record<string, unknown>> = [];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith("/api/v1/automation/recipes")) return new Response(JSON.stringify(recipes), { status: 200 });
        if (url.endsWith("/api/v1/automation/runs")) return new Response(JSON.stringify(runs), { status: 200 });
        if (url.endsWith("/api/v1/exports/profiles")) return new Response(JSON.stringify([]), { status: 200 });
        if (url.includes("/api/v1/automation/exceptions")) {
          return new Response(
            JSON.stringify([
              {
                id: 1,
                recipe_id: 1,
                run_id: 1,
                kind: "unseen_layout",
                severity: "warning",
                status: "open",
                source_file: "new_q4.csv",
                layout_key: "abc",
                import_id: 2,
                review_id: 3,
                title: "Layout review needed: new_q4.csv",
                reason: "Unseen layout",
                action_hint: "review_mapping",
                created_at: "2026-11-29T12:00:00Z",
                resolved_at: null,
              },
            ]),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/automation/notifications")) return new Response(JSON.stringify([]), { status: 200 });
        if (url.endsWith("/api/v1/automation/worker")) {
          return new Response(
            JSON.stringify({
              status: "running",
              pid: 4242,
              started_at: "2026-11-29T10:00:00Z",
              last_heartbeat_at: "2026-11-29T12:00:00Z",
              active_jobs: 0,
              scheduled_jobs: [{ job_id: "recipe:1:schedule", next_run_at: "2026-11-30T08:00:00Z" }],
              disk_free_mb: 25000,
              os_service_installed: true,
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/gmail/status")) {
          return new Response(
            JSON.stringify({
              status: "connected",
              has_client_config: true,
              client_id_hint: "...cid",
              account_email: "hr@example.com",
              scopes: ["https://www.googleapis.com/auth/gmail.readonly"],
              reauth_reason: null,
              offline_mode: false,
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/automation/wizard/discover") && init?.method === "POST") {
          return new Response(
            JSON.stringify({
              samples: [
                {
                  message_id: "m1",
                  filename: "kpi_q1.csv",
                  table_name: "kpi_q1",
                  layout_key: "layout1",
                  header_row: 0,
                  headers: ["emp_id", "name", "dept", "target", "actual"],
                  suggested_mapping: { "0": "employee_id", "1": "employee_name", "2": "department", "3": "target", "4": "actual" },
                  confidences: { "0": 1, "1": 1, "2": 1, "3": 1, "4": 1 },
                  overall_confidence: 1.0,
                  sample_rows: [["E1", "Asha", "Sales", 100, 110]],
                  kpi_preview: [{ employee_name: "Asha", department: "Sales", kpi_name: "Revenue", target: 100, actual: 110, achievement_pct: 110 }],
                },
              ],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/automation/wizard/complete") && init?.method === "POST") {
          const rec = {
            id: 1,
            name: "Gmail KPI (hr@example.com)",
            version: 1,
            enabled: true,
            paused_reason: null,
            sources: { gmail: { enabled: true } },
            processing: {},
            outputs: { formats: ["xlsx", "html"] },
            exports: { profiles: [] },
            triggers: { schedule_kind: "daily", time_hhmm: "08:00", timezone: "UTC" },
            notifications: {},
            last_run_at: null,
            last_success_at: null,
            created_at: "2026-11-29T12:00:00Z",
            updated_at: "2026-11-29T12:00:00Z",
          };
          recipes.push(rec);
          return new Response(JSON.stringify({ recipe: rec, worker_registered: true, worker_message: "Registered" }), { status: 200 });
        }
        if (url.endsWith("/api/v1/automation/recipes/1/run") && init?.method === "POST") {
          const run = {
            id: 10,
            recipe_id: 1,
            recipe_name: "Gmail KPI (hr@example.com)",
            recipe_version: 1,
            trigger_type: "manual",
            dry_run: false,
            status: "completed",
            current_stage: "export",
            stages: { fetch: { status: "done" }, extract: { status: "done" }, report: { status: "done" } },
            file_outcomes: [],
            outputs: [{ format: "xlsx", path: "C:/reports/r.xlsx" }],
            export_results: [],
            logs: ["Stage report done"],
            files_seen: 1,
            files_processed: 1,
            files_quarantined: 0,
            files_failed: 0,
            records_computed: 5,
            error_message: null,
            started_at: "2026-11-29T12:05:00Z",
            finished_at: "2026-11-29T12:05:01Z",
            duration_ms: 420,
          };
          runs.push(run);
          return new Response(JSON.stringify(run), { status: 200 });
        }
        return new Response("not found", { status: 404 });
      }),
    );

    renderPage();

    // Worker health panel renders
    expect(await screen.findByText(/PID 4242/)).toBeInTheDocument();

    // Open Setup Wizard -> Step 1 -> Step 2 -> Step 3 (KPI preview) -> Activate
    await userEvent.click(screen.getByRole("button", { name: /Setup Wizard/ }));
    expect(await screen.findByTestId("recipe-wizard")).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: /Next: Sender/ }));
    await userEvent.type(screen.getByLabelText("Wizard sender emails"), "hr@example.com");
    await userEvent.click(screen.getByRole("button", { name: /Find sample & detect layout/ }));
    expect(await screen.findByText("110.0%")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Confirm & Activate Automation/ }));

    // Recipe appears -> Run now -> switches to Run History & shows Run Detail
    expect(await screen.findByText("Gmail KPI (hr@example.com)")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Run now Gmail KPI/ }));
    expect(await screen.findByTestId("run-detail-card")).toBeInTheDocument();

    // Exceptions Inbox shows quarantined layout with Review mapping link
    await userEvent.click(screen.getByRole("button", { name: /Exceptions Inbox/ }));
    expect(await screen.findByText("Layout review needed: new_q4.csv")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Review mapping/ })).toBeInTheDocument();
  });
});
