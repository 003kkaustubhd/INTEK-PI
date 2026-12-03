import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Sidebar } from "./Sidebar";
import { WelcomeSetupModal } from "./WelcomeSetupModal";

const mockFetchSettings = vi.fn();
const mockUpdateSettings = vi.fn();
const mockFetchStorage = vi.fn();
const mockCreateWatchedFolder = vi.fn();

vi.mock("@/services/backend", () => ({
  getBackendStatus: vi.fn().mockResolvedValue({ state: "ready" }),
  resetConnection: vi.fn(),
  restartBackend: vi.fn(),
}));

vi.mock("@tauri-apps/plugin-dialog", () => ({
  open: vi
    .fn()
    .mockResolvedValueOnce("D:/HR/Custom Reports")
    .mockResolvedValueOnce("D:/HR/KPI Drop"),
}));

vi.mock("@/services/api", () => ({
  fetchSettings: () => mockFetchSettings(),
  updateSettings: (patch: unknown) => mockUpdateSettings(patch),
  fetchStorageInventory: () => mockFetchStorage(),
  createWatchedFolder: (body: unknown) => mockCreateWatchedFolder(body),
}));

describe("Sidebar collapse & WelcomeSetupModal", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    mockFetchSettings.mockResolvedValue({
      offline_mode: false,
      auto_accept_mappings: false,
      mapping_confidence_threshold: 0.8,
      no_retention_mode: false,
      record_file_hashes: true,
      record_job_history: true,
      reports_output_dir: "",
      onboarding_completed: false,
    });
    mockUpdateSettings.mockImplementation(async (patch: Record<string, unknown>) => ({
      offline_mode: false,
      auto_accept_mappings: false,
      mapping_confidence_threshold: 0.8,
      no_retention_mode: false,
      record_file_hashes: true,
      record_job_history: true,
      reports_output_dir: "",
      onboarding_completed: true,
      ...patch,
    }));
    mockFetchStorage.mockResolvedValue({
      data_dir: "C:/Users/Test/AppData/Roaming/INTEK-PI",
      db_path: "C:/Users/Test/AppData/Roaming/INTEK-PI/intek_pi.db",
      db_size_bytes: 1024,
      reports_dir: "C:/Users/Test/Desktop/INTEK-PI Reports",
      reports_size_bytes: 0,
      reports_file_count: 0,
      logs_dir: "C:/Users/Test/AppData/Roaming/INTEK-PI/logs",
      logs_size_bytes: 0,
      attachments_dir: "C:/Users/Test/AppData/Roaming/INTEK-PI/gmail_attachments",
      attachments_size_bytes: 0,
      attachments_file_count: 0,
      bi_exports_size_bytes: 0,
      permissions_hardened: true,
      counts: {},
      processed_files: [],
    });
  });

  it("collapses and expands the sidebar and persists state in localStorage", () => {
    render(
      <MemoryRouter>
        <Sidebar />
      </MemoryRouter>,
    );
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(nav.getAttribute("data-collapsed")).toBe("false");
    expect(screen.getByText("INTEK-PI")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(nav.getAttribute("data-collapsed")).toBe("true");
    expect(window.localStorage.getItem("intek-pi-sidebar-collapsed")).toBe("1");

    fireEvent.click(screen.getByRole("button", { name: "Expand sidebar" }));
    expect(nav.getAttribute("data-collapsed")).toBe("false");
    expect(window.localStorage.getItem("intek-pi-sidebar-collapsed")).toBe("0");
  });

  it("shows WelcomeSetupModal on first run, lets user pick a custom folder, and completes onboarding", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <WelcomeSetupModal />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Welcome to INTEK-PI")).toBeInTheDocument();
    expect(await screen.findByText("C:/Users/Test/Desktop/INTEK-PI Reports")).toBeInTheDocument();

    // Hover tooltips exist in DOM for buttons
    expect(
      screen.getByText(/Pick any folder on your PC where Excel, PDF, CSV, and HTML reports will be saved/i),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Change folder/i }));
    expect(await screen.findByText("D:/HR/Custom Reports")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Choose folder/i }));
    expect(await screen.findByText("D:/HR/KPI Drop")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Looks good, get started/i }));
    await waitFor(() =>
      expect(mockCreateWatchedFolder).toHaveBeenCalledWith({
        path: "D:/HR/KPI Drop",
        recursive: true,
        watch_new_only: true,
        include_patterns: [],
      }),
    );
    await waitFor(() =>
      expect(mockUpdateSettings).toHaveBeenCalledWith({
        onboarding_completed: true,
        reports_output_dir: "D:/HR/Custom Reports",
      }),
    );
  });
});
