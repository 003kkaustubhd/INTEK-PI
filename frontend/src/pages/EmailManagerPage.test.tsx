import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { EmailManagerPage } from "@/pages/EmailManagerPage";
import { resetConnection } from "@/services/backend";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
import { invoke } from "@tauri-apps/api/core";

const READY = { state: "ready", baseUrl: "http://127.0.0.1:5555", token: "g".repeat(64) } as const;

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <EmailManagerPage />
    </QueryClientProvider>,
  );
}

describe("EmailManagerPage (M6B)", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    resetConnection();
    vi.mocked(invoke).mockReset();
    vi.mocked(invoke).mockResolvedValue(READY);
  });

  it("connects, searches with pagination, shows attachment metadata before download, downloads, and disconnects", async () => {
    let status = {
      status: "connected" as "not_configured" | "connected" | "needs_reauth",
      has_client_config: true,
      client_id_hint: "...fakeclient",
      account_email: "hr@example.com" as string | null,
      scopes: ["https://www.googleapis.com/auth/gmail.readonly"],
      reauth_reason: null as string | null,
      offline_mode: false,
    };
    const history: Array<Record<string, unknown>> = [];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith("/api/v1/gmail/status")) {
          return new Response(JSON.stringify(status), { status: 200 });
        }
        if (url.endsWith("/api/v1/gmail/history")) {
          return new Response(JSON.stringify(history), { status: 200 });
        }
        if (url.endsWith("/api/v1/gmail/search") && init?.method === "POST") {
          const body = JSON.parse(String(init.body)) as { page_token?: string | null };
          if (!body.page_token) {
            return new Response(
              JSON.stringify({
                query: "from:hr@example.com has:attachment",
                next_page_token: "p2",
                result_size_estimate: 2,
                messages: [
                  {
                    message_id: "m1",
                    thread_id: "t1",
                    sender: "hr@example.com",
                    subject: "Q1 KPI Report",
                    received_at: "2026-02-01",
                    snippet: "Attached",
                    attachments: [
                      {
                        attachment_id: "a1",
                        filename: "kpi_q1.csv",
                        mime_type: "text/csv",
                        size_bytes: 4096,
                        supported: true,
                      },
                    ],
                  },
                ],
              }),
              { status: 200 },
            );
          }
          return new Response(
            JSON.stringify({
              query: "from:hr@example.com has:attachment",
              next_page_token: null,
              result_size_estimate: 2,
              messages: [
                {
                  message_id: "m2",
                  thread_id: "t2",
                  sender: "hr@example.com",
                  subject: "Q2 KPI Report",
                  received_at: "2026-03-01",
                  snippet: "Attached Q2",
                  attachments: [],
                },
              ],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/gmail/download") && init?.method === "POST") {
          const row = {
            id: 1,
            message_id: "m1",
            thread_id: "t1",
            attachment_id: "a1",
            sender: "hr@example.com",
            subject: "Q1 KPI Report",
            received_at: "2026-02-01",
            filename: "kpi_q1.csv",
            mime_type: "text/csv",
            size_bytes: 4096,
            sha256: "a".repeat(64),
            local_path: "C:/data/gmail_attachments/aaa_kpi_q1.csv",
            import_id: 7,
            status: "imported",
            error_code: null,
            error_message: null,
            created_at: "2026-11-29T12:00:00Z",
            updated_at: "2026-11-29T12:00:00Z",
          };
          history.push(row);
          return new Response(JSON.stringify([row]), { status: 200 });
        }
        if (url.includes("/api/v1/gmail/disconnect") && init?.method === "POST") {
          status = { ...status, status: "not_configured", account_email: null };
          return new Response(JSON.stringify(status), { status: 200 });
        }
        return new Response("not found", { status: 404 });
      }),
    );

    renderPage();

    expect(await screen.findByText(/Connected as hr@example.com/)).toBeInTheDocument();

    // Search -> attachment type & size shown before download -> Load next page
    await userEvent.type(screen.getByLabelText("Sender"), "hr@example.com");
    await userEvent.click(screen.getByRole("button", { name: /Search Gmail/ }));

    expect(await screen.findByText("Q1 KPI Report")).toBeInTheDocument();
    expect(screen.getByText(/text\/csv · 4\.0 KB/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Load next page/ }));
    expect(await screen.findByText("Q2 KPI Report")).toBeInTheDocument();

    // Download attachment -> appears in history table
    await userEvent.click(screen.getByRole("button", { name: "Download kpi_q1.csv" }));
    expect(await screen.findByText("imported")).toBeInTheDocument();

    // Disconnect with confirmation dialog
    await userEvent.click(screen.getByRole("button", { name: /^Disconnect$/ }));
    const confirmBtns = await screen.findAllByRole("button", { name: /^Disconnect$/ });
    await userEvent.click(confirmBtns[confirmBtns.length - 1]);
    await waitFor(() => expect(screen.getByText("Not connected")).toBeInTheDocument());
  });
});
