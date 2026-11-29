import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";
import { NAV_ITEMS } from "@/components/layout/nav";

// Mock the real boundary: Tauri's IPC. The app code under test is unchanged.
vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));

import { invoke } from "@tauri-apps/api/core";
import { resetConnection } from "@/services/backend";

type Status = { state: "starting" } | { state: "failed"; error: string } | { state: "ready"; baseUrl: string; token: string };
const getBackendStatus = {
  mockReset: () => vi.mocked(invoke).mockReset(),
  mockResolvedValue: (s: Status) => vi.mocked(invoke).mockResolvedValue(s),
};

const READY = { state: "ready", baseUrl: "http://127.0.0.1:5555", token: "x".repeat(64) } as const;

const health = {
  status: "ok",
  version: "0.1.0",
  uptime_seconds: 12,
  database: { ok: true, journal_mode: "wal", schema_version: 1 },
};
const overview = {
  counters: { emails_imported: 0, files_imported: 0, documents_processed: 0, reports_generated: 0, scheduled_jobs: 0 },
  gmail: { status: "not_configured" },
  offline_mode: false,
  recent_activity: [{ ts: "2026-11-26T10:00:00+00:00", kind: "system", message: "Backend started (schema v1)" }],
};

function mockFetch(routes: Record<string, unknown>) {
  const calls: { url: string; auth: string | null }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      calls.push({ url, auth: headers.get("authorization") });
      const path = Object.keys(routes).find((p) => url.endsWith(p));
      if (!path) return new Response("nope", { status: 404 });
      return new Response(JSON.stringify(routes[path]), { status: 200 });
    }),
  );
  return calls;
}

function renderApp(path = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("desktop UI", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    resetConnection();
    getBackendStatus.mockReset();
    vi.unstubAllGlobals();
  });

  it("shows all ten sections in the sidebar", () => {
    getBackendStatus.mockResolvedValue({ state: "starting" });
    renderApp();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(nav.querySelectorAll("a")).toHaveLength(10);
    for (const item of NAV_ITEMS) expect(screen.getByRole("link", { name: item.label })).toBeInTheDocument();
  });

  it("shows a startup state while the backend is starting", async () => {
    getBackendStatus.mockResolvedValue({ state: "starting" });
    renderApp();
    expect(await screen.findByText(/Starting the local backend/)).toBeInTheDocument();
  });

  it("shows an error state, not a crash, when the backend failed", async () => {
    getBackendStatus.mockResolvedValue({ state: "failed", error: "port in use" });
    renderApp();
    expect(await screen.findByText("The local backend is not running")).toBeInTheDocument();
    expect(screen.getByText("port in use")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Restart backend" })).toBeInTheDocument();
    // Navigation still works.
    expect(screen.getByRole("link", { name: "Settings" })).toBeInTheDocument();
  });

  it("renders the overview with real health data over the authenticated channel", async () => {
    getBackendStatus.mockResolvedValue(READY);
    const calls = mockFetch({ "/api/v1/health": health, "/api/v1/overview": overview });
    renderApp();
    expect(await screen.findByText("Healthy")).toBeInTheDocument();
    expect(screen.getByText("Not configured")).toBeInTheDocument();
    expect(screen.getByText("Journal mode: WAL")).toBeInTheDocument();
    expect(screen.getByText("Backend started (schema v1)")).toBeInTheDocument();
    expect(calls.length).toBeGreaterThan(0);
    for (const c of calls) {
      expect(c.url.startsWith("http://127.0.0.1:")).toBe(true); // loopback only
      expect(c.auth).toBe(`Bearer ${READY.token}`); // every request is authenticated
    }
  });

  it("shows an unreachable-backend state when health calls fail", async () => {
    getBackendStatus.mockResolvedValue(READY);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("network")));
    renderApp();
    await waitFor(() => expect(screen.getByText("Lost contact with the local backend")).toBeInTheDocument());
  });

  it("navigates to Integrations from the sidebar", async () => {
    getBackendStatus.mockResolvedValue(READY);
    mockFetch({
      "/api/v1/health": health,
      "/api/v1/overview": overview,
      "/api/v1/exports/destinations": [],
      "/api/v1/exports/google/status": { connected: false, has_client_config: false, account_email: null, scopes: [], offline_mode: false },
      "/api/v1/exports/profiles": [],
      "/api/v1/exports/approvals?status=awaiting_approval": [],
      "/api/v1/exports/audit": [],
    });
    renderApp();
    await userEvent.click(screen.getByRole("link", { name: "Integrations" }));
    expect(await screen.findByText(/Integrations & Export Destinations/)).toBeInTheDocument();
  });
});

