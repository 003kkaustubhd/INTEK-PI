import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "./SettingsPage";

vi.mock("@/services/backend", () => ({
  getBackendStatus: vi.fn().mockResolvedValue({ state: "ready" }),
  resetConnection: vi.fn(),
  restartBackend: vi.fn(),
}));

const mockFetchSettings = vi.fn();
const mockUpdateSettings = vi.fn();
const mockFetchStorage = vi.fn();
const mockDeleteFile = vi.fn();
const mockDeleteEverything = vi.fn();

vi.mock("@/services/api", () => ({
  fetchHealth: vi.fn().mockResolvedValue({
    status: "ok",
    version: "0.1.0",
    uptime_seconds: 10,
    database: { ok: true, journal_mode: "wal", schema_version: 8 },
  }),
  fetchSettings: () => mockFetchSettings(),
  updateSettings: (patch: unknown) => mockUpdateSettings(patch),
  fetchStorageInventory: () => mockFetchStorage(),
  fetchDiagnosticBundle: vi.fn().mockResolvedValue({ app: "INTEK-PI", version: "1.1.1", logs: { backend: [], shell: [] } }),
  checkForUpdates: vi.fn().mockResolvedValue({
    current_version: "1.1.1",
    latest_version: "1.1.1",
    tag_name: "v1.1.1",
    update_available: false,
    release_notes: "",
    asset_size_bytes: 0,
  }),
  downloadVerifiedUpdate: vi.fn(),
  deleteProcessedForFile: (id: number) => mockDeleteFile(id),
  deleteAllProcessed: vi.fn(),
  deleteAllReports: vi.fn(),
  deleteAllLogs: vi.fn(),
  deleteEverything: () => mockDeleteEverything(),
}));

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <SettingsPage />
    </QueryClientProvider>,
  );
}

describe("SettingsPage (M8B retention & no-retention controls)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockFetchSettings.mockResolvedValue({
      offline_mode: false,
      auto_accept_mappings: false,
      mapping_confidence_threshold: 0.8,
      no_retention_mode: false,
      record_file_hashes: true,
      record_job_history: true,
    });
    mockUpdateSettings.mockImplementation(async (patch: Record<string, unknown>) => ({
      offline_mode: false,
      auto_accept_mappings: false,
      mapping_confidence_threshold: 0.8,
      no_retention_mode: false,
      record_file_hashes: true,
      record_job_history: true,
      ...patch,
    }));
    mockFetchStorage.mockResolvedValue({
      data_dir: "C:/Users/Test/AppData/Roaming/INTEK-PI",
      db_path: "C:/Users/Test/AppData/Roaming/INTEK-PI/intek_pi.db",
      db_size_bytes: 65536,
      reports_dir: "C:/Users/Test/AppData/Roaming/INTEK-PI/reports",
      reports_size_bytes: 12288,
      reports_file_count: 2,
      logs_dir: "C:/Users/Test/AppData/Roaming/INTEK-PI/logs",
      logs_size_bytes: 2048,
      attachments_dir: "C:/Users/Test/AppData/Roaming/INTEK-PI/gmail_attachments",
      attachments_size_bytes: 0,
      attachments_file_count: 0,
      bi_exports_size_bytes: 0,
      permissions_hardened: true,
      counts: { kpi_records: 12 },
      processed_files: [{ import_id: 7, source_file: "kpi_clean.csv", records: 12 }],
    });
    mockDeleteFile.mockResolvedValue({ deleted_import_id: 7, kpi_records_deleted: 12 });
    mockDeleteEverything.mockResolvedValue({ status: "deleted", files_removed: 2, log_files_cleared: 1 });
  });

  it("renders storage inventory, user-only badge, and toggles no-retention mode", async () => {
    renderPage();
    expect(await screen.findByText("User-only folder permissions")).toBeInTheDocument();
    expect(screen.getByText("kpi_clean.csv")).toBeInTheDocument();
    expect(screen.getByText("12 KPI rows")).toBeInTheDocument();

    const noRetentionToggle = await screen.findByLabelText(/No-retention mode/i);
    fireEvent.click(noRetentionToggle);
    await waitFor(() => expect(mockUpdateSettings).toHaveBeenCalledWith({ no_retention_mode: true }));
  });

  it("deletes processed data for a single file", async () => {
    renderPage();
    await screen.findByText("kpi_clean.csv");
    fireEvent.click(screen.getByRole("button", { name: /^Delete$/i }));
    await waitFor(() => expect(mockDeleteFile).toHaveBeenCalledWith(7));
  });
});
