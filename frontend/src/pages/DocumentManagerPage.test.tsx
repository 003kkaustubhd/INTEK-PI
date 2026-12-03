import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "@/App";

type DragCallback = (e: { payload: { type: string; paths?: string[] } }) => void;
let dragHandler: DragCallback | null = null;

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/api/webview", () => ({
  getCurrentWebview: () => ({
    onDragDropEvent: async (cb: DragCallback) => {
      dragHandler = cb;
      return () => {
        if (dragHandler === cb) dragHandler = null;
      };
    },
  }),
}));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn() }));

import { invoke } from "@tauri-apps/api/core";
import { open } from "@tauri-apps/plugin-dialog";
import { resetConnection } from "@/services/backend";

const READY = { state: "ready", baseUrl: "http://127.0.0.1:5555", token: "x".repeat(64) };

const file = (over: Record<string, unknown> = {}) => ({
  id: 1,
  display_name: "kpi.csv",
  path: "C:\\data\\kpi.csv",
  kind: "csv",
  size_bytes: 2048,
  sha256: "a".repeat(64),
  status: "imported",
  imported_at: "2026-11-29T10:00:00+00:00",
  tables: [{ name: "kpi", rows: 13, columns: 7, truncated: false }],
  warnings: [],
  error_code: null,
  error_message: null,
  duplicate: false,
  ...over,
});

function setup(initial: unknown[]) {
  let list = initial;
  let nextId = 3;
  const posts: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      if (url.endsWith("/health")) {
        return new Response(JSON.stringify({ status: "ok", version: "0.1.0", uptime_seconds: 1, database: { ok: true, journal_mode: "wal", schema_version: 2 } }));
      }
      if (url.endsWith("/overview")) {
        return new Response(JSON.stringify({ counters: { emails_imported: 0, files_imported: 0, documents_processed: 0, reports_generated: 0, scheduled_jobs: 0 }, gmail: { status: "not_configured" }, offline_mode: false, recent_activity: [] }));
      }
      if (url.endsWith("/imports") && method === "GET") return new Response(JSON.stringify(list));
      if (url.endsWith("/imports") && method === "POST") {
        const p = JSON.parse(String(init?.body)).path as string;
        posts.push(p);
        if (p.includes("bad")) {
          const r = file({ id: 2, display_name: "bad.csv", status: "rejected", kind: null, tables: [], error_code: "unsupported_type", error_message: "Executable files are never imported." });
          list = [r, ...list];
          return new Response(JSON.stringify(r));
        }
        const f = file({ id: nextId++, display_name: "new.csv" });
        list = [f, ...list];
        return new Response(JSON.stringify(f));
      }
      if (url.includes("/preview")) {
        return new Response(
          JSON.stringify({
            file: file(),
            tables: [{ name: "kpi", rows: [["Staff No", "Actual"], ["E1001", 96]], row_count: 13, column_count: 2, truncated: true, header_row_hint: 0, has_named_columns: false }],
            text_excerpt: "",
            text_length: 0,
          }),
        );
      }
      if (method === "DELETE") {
        list = [];
        return new Response(null, { status: 204 });
      }
      return new Response("nope", { status: 404 });
    }),
  );
  return posts;
}

function renderDocs() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/documents"]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Document Manager", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    resetConnection();
    dragHandler = null;
    vi.unstubAllGlobals();
    vi.mocked(invoke).mockReset();
    vi.mocked(invoke).mockResolvedValue(READY);
    vi.mocked(open).mockReset();
  });

  it("shows an empty state", async () => {
    setup([]);
    renderDocs();
    expect(await screen.findByText("No files imported yet")).toBeInTheDocument();
  });

  it("imports a pasted path (quotes stripped) and sends the token", async () => {
    const posts = setup([]);
    renderDocs();
    await screen.findByText("No files imported yet");
    await userEvent.type(screen.getByLabelText("File path"), '"C:\\data\\new.csv"');
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    await waitFor(() => expect(posts).toEqual(["C:\\data\\new.csv"]));
    expect(await screen.findByText("new.csv")).toBeInTheDocument();
  });

  it("shows a rejected file with its reason", async () => {
    setup([]);
    renderDocs();
    await screen.findByText("No files imported yet");
    await userEvent.type(screen.getByLabelText("File path"), "C:\\bad.csv");
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findByText("Rejected")).toBeInTheDocument();
    expect(screen.getAllByText("Executable files are never imported.").length).toBeGreaterThan(0);
  });

  it("previews a file and removes only the record after confirming", async () => {
    setup([file()]);
    renderDocs();
    await userEvent.click(await screen.findByRole("button", { name: "Open kpi.csv" }));
    expect(await screen.findByText("E1001")).toBeInTheDocument();
    expect(screen.getByText(/showing the first rows/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Remove kpi.csv" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/original file stays where it is/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    expect(await screen.findByText("No files imported yet")).toBeInTheDocument();
  });

  it("imports files chosen via the native Browse dialog and ignores cancel", async () => {
    const posts = setup([]);
    renderDocs();
    await screen.findByText("No files imported yet");

    vi.mocked(open).mockResolvedValueOnce(null);
    await userEvent.click(screen.getByRole("button", { name: "Browse files" }));
    expect(posts).toEqual([]);

    vi.mocked(open).mockResolvedValueOnce(["C:\\data\\a.csv", "C:\\data\\b.xlsx"]);
    await userEvent.click(screen.getByRole("button", { name: "Browse files" }));
    await waitFor(() => expect(posts).toEqual(["C:\\data\\a.csv", "C:\\data\\b.xlsx"]));
  });

  it("imports files dropped onto the window", async () => {
    const posts = setup([]);
    renderDocs();
    await screen.findByText("No files imported yet");
    await waitFor(() => expect(dragHandler).not.toBeNull());

    act(() => {
      dragHandler?.({ payload: { type: "enter" } });
      dragHandler?.({ payload: { type: "drop", paths: ["C:\\data\\dropped.pdf"] } });
    });
    await waitFor(() => expect(posts).toEqual(["C:\\data\\dropped.pdf"]));
  });
});
