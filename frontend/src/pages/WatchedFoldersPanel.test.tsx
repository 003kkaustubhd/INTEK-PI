import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { WatchedFoldersPanel } from "@/pages/WatchedFoldersPanel";
import type { WatchedFile } from "@/services/api";
import { resetConnection } from "@/services/backend";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn() }));

import { invoke } from "@tauri-apps/api/core";

const READY = { state: "ready", baseUrl: "http://127.0.0.1:5555", token: "w".repeat(64) } as const;

const FOLDER = {
  id: 1,
  path: "C:\\Reports\\Drop",
  label: "Drop",
  recursive: true,
  enabled: true,
  include_extensions: ["csv", "xlsx"],
  include_patterns: [],
  exclude_patterns: ["~$*", "*.tmp"],
  copy_to_storage: false,
  status: "active",
  last_error: null,
  last_scanned_at: "2026-11-29T12:00:00Z",
  created_at: "2026-11-29T12:00:00Z",
  updated_at: "2026-11-29T12:00:00Z",
  total_files: 1,
  pending_files: 1,
  processed_files: 0,
};

const FILE_NEW = {
  id: 10,
  folder_id: 1,
  path: "C:\\Reports\\Drop\\kpi_jan.csv",
  stored_path: null,
  display_name: "kpi_jan.csv",
  size_bytes: 2048,
  mtime_ns: 123456,
  sha256: "a".repeat(64),
  previous_sha256: null,
  status: "new",
  ignored: false,
  import_id: null,
  error_code: null,
  error_message: null,
  first_seen_at: "2026-11-29T12:00:00Z",
  last_seen_at: "2026-11-29T12:00:00Z",
  processed_at: null,
};

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <WatchedFoldersPanel />
    </QueryClientProvider>,
  );
}

describe("WatchedFoldersPanel (M6A)", () => {
  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    resetConnection();
    vi.mocked(invoke).mockReset();
    vi.mocked(invoke).mockResolvedValue(READY);
  });

  it("lists watched folders and detections, processes a file, ignores/unignores, and only calls loopback", async () => {
    const urls: string[] = [];
    let currentFile: WatchedFile = { ...FILE_NEW };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        urls.push(url);
        if (url.endsWith("/api/v1/watched-folders") && (!init?.method || init.method === "GET")) {
          return new Response(JSON.stringify([FOLDER]), { status: 200 });
        }
        if (url.includes("/api/v1/watched-folders/files") && (!init?.method || init.method === "GET")) {
          return new Response(JSON.stringify([currentFile]), { status: 200 });
        }
        if (url.endsWith("/api/v1/watched-folders/files/10/ignore") && init?.method === "POST") {
          const body = JSON.parse(String(init.body)) as { ignored: boolean };
          currentFile = { ...currentFile, ignored: body.ignored, status: body.ignored ? "ignored" : "new" };
          return new Response(JSON.stringify(currentFile), { status: 200 });
        }
        if (url.endsWith("/api/v1/watched-folders/files/10/process") && init?.method === "POST") {
          currentFile = { ...currentFile, status: "processed", import_id: 5 };
          return new Response(JSON.stringify({ file: currentFile, import_id: 5, status: "processed" }), { status: 200 });
        }
        return new Response("not found", { status: 404 });
      }),
    );

    renderPanel();

    expect(await screen.findByText("Drop")).toBeInTheDocument();
    expect(await screen.findByText("kpi_jan.csv")).toBeInTheDocument();

    // Ignore -> Unignore -> Process
    await userEvent.click(screen.getByRole("button", { name: "Ignore kpi_jan.csv" }));
    expect(await screen.findByRole("button", { name: "Unignore kpi_jan.csv" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Unignore kpi_jan.csv" }));
    expect(await screen.findByRole("button", { name: "Process kpi_jan.csv" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Process kpi_jan.csv" }));
    await waitFor(() => expect(screen.getByText("processed")).toBeInTheDocument());

    // Zero external network activity
    expect(urls.length).toBeGreaterThan(0);
    for (const u of urls) expect(u.startsWith("http://127.0.0.1:")).toBe(true);
  });
});
