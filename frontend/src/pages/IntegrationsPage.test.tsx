import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ExportToDropdown } from "@/components/common/ExportToDropdown";
import { IntegrationsPage } from "@/pages/IntegrationsPage";
import { resetConnection } from "@/services/backend";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
import { invoke } from "@tauri-apps/api/core";

const READY = { state: "ready", baseUrl: "http://127.0.0.1:5555", token: "e".repeat(64) } as const;

const DESTS = [
  {
    id: "local_files",
    name: "Files for BI tools (CSV & Excel)",
    description: "Local CSV/XLSX drop folder",
    group: "local",
    requires_internet: false,
    requires_approval: false,
    auth_type: "none",
    supports_delete: false,
    supports_live_refresh: true,
    status: { available: true, reason: null, connected: true, account_email: null },
  },
  {
    id: "looker_studio",
    name: "Looker Studio (Live Dashboard)",
    description: "Publish to Looker Studio",
    group: "cloud",
    requires_internet: true,
    requires_approval: true,
    auth_type: "google_oauth",
    supports_delete: true,
    supports_live_refresh: true,
    status: { available: true, reason: null, connected: true, account_email: "hr@example.com" },
  },
];

const PREVIEW = {
  destination_id: "looker_studio",
  destination_name: "Looker Studio (Live Dashboard)",
  group: "cloud",
  requires_approval: true,
  target_summary: "Looker Studio via Google Sheet 'KPI'",
  remote_storage_note: "Publishes to Google Sheet.",
  tables: [{ name: "department_summary", columns: ["Department", "Avg Achievement %"], row_count: 2, sample_rows: [["Sales", 105]] }],
  total_rows: 2,
  fields_included: ["Department", "Avg Achievement %"],
  excluded_fields: [],
  anonymize_mode: "none",
  payload_hash: "h".repeat(64),
};

describe("M8A ExportToDropdown & IntegrationsPage", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    resetConnection();
    vi.mocked(invoke).mockReset();
    vi.mocked(invoke).mockResolvedValue(READY);
  });

  it("groups Export-to dropdown Local/Cloud and requires checkbox consent before publishing to Looker Studio", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith("/api/v1/exports/destinations")) return new Response(JSON.stringify(DESTS), { status: 200 });
        if (url.endsWith("/api/v1/exports/preview") && init?.method === "POST") {
          return new Response(JSON.stringify(PREVIEW), { status: 200 });
        }
        if (url.endsWith("/api/v1/exports/execute") && init?.method === "POST") {
          return new Response(
            JSON.stringify({
              destination_id: "looker_studio",
              status: "published",
              remote_id: "sheet_1:0",
              remote_url: "https://docs.google.com/spreadsheets/d/sheet_1/edit",
              looker_url: "https://lookerstudio.google.com/reporting/create?ds.ds0.connector=googleSheets",
              local_paths: [],
              row_count: 2,
              payload_hash: PREVIEW.payload_hash,
              error_message: null,
            }),
            { status: 200 },
          );
        }
        return new Response("not found", { status: 404 });
      }),
    );

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <ExportToDropdown />
      </QueryClientProvider>,
    );

    const select = await screen.findByLabelText("Export to destination");
    await waitFor(() => expect(screen.getByText("Looker Studio (Live Dashboard)")).toBeInTheDocument());
    await userEvent.selectOptions(select, "looker_studio");

    // Preview modal opens; Approve & Publish is disabled until checkbox is checked
    const publishBtn = await screen.findByRole("button", { name: "Approve & Publish" });
    expect(publishBtn).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox"));
    expect(publishBtn).toBeEnabled();

    await userEvent.click(publishBtn);
    expect(await screen.findByText("Open in Looker Studio")).toBeInTheDocument();
  });

  it("renders IntegrationsPage with Awaiting approval queue and approves a pending cloud export", async () => {
    let approvals = [
      {
        id: 7,
        profile_id: 1,
        profile_name: "Exec Looker",
        destination_id: "looker_studio",
        run_id: 3,
        status: "awaiting_approval",
        payload_hash: PREVIEW.payload_hash,
        preview: PREVIEW,
        remote_id: null,
        remote_url: null,
        looker_url: null,
        error_message: null,
        created_at: "2026-11-29T12:00:00Z",
        expires_at: "2026-12-02T12:00:00Z",
        decided_at: null,
      },
    ];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith("/api/v1/exports/destinations")) return new Response(JSON.stringify(DESTS), { status: 200 });
        if (url.endsWith("/api/v1/exports/google/status")) {
          return new Response(JSON.stringify({ connected: true, has_client_config: true, account_email: "hr@example.com", scopes: [], offline_mode: false }), { status: 200 });
        }
        if (url.endsWith("/api/v1/exports/profiles")) return new Response(JSON.stringify([]), { status: 200 });
        if (url.includes("/api/v1/exports/approvals") && (!init?.method || init.method === "GET")) {
          return new Response(JSON.stringify(approvals), { status: 200 });
        }
        if (url.endsWith("/api/v1/exports/approvals/7/approve") && init?.method === "POST") {
          const updated = { ...approvals[0], status: "published", looker_url: "https://lookerstudio.google.com/reporting/create?x=1" };
          approvals = [];
          return new Response(JSON.stringify(updated), { status: 200 });
        }
        if (url.endsWith("/api/v1/exports/audit")) return new Response(JSON.stringify([]), { status: 200 });
        return new Response("not found", { status: 404 });
      }),
    );

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <IntegrationsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Exec Looker")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Approve Exec Looker" }));
    expect(await screen.findByText("No cloud exports awaiting approval")).toBeInTheDocument();
  });
});
