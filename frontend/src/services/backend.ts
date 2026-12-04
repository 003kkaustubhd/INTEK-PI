import { invoke } from "@tauri-apps/api/core";
import { z } from "zod";

export const BackendStatusSchema = z.discriminatedUnion("state", [
  z.object({ state: z.literal("starting") }),
  z.object({ state: z.literal("ready"), baseUrl: z.string(), token: z.string() }),
  z.object({ state: z.literal("failed"), error: z.string() }),
]);
export type BackendStatus = z.infer<typeof BackendStatusSchema>;

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status?: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function isTauri(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

/** Asks the Rust shell for the backend address and per-launch token (IPC, never the network). */
export async function getBackendStatus(): Promise<BackendStatus> {
  if (!isTauri()) {
    return {
      state: "failed",
      error: "Not running inside the desktop shell. Start the app with `npm run dev` from the repository root.",
    };
  }
  return BackendStatusSchema.parse(await invoke("get_backend_info"));
}

export async function restartBackend(): Promise<void> {
  await invoke("restart_backend");
}

export async function openReportFolder(path: string): Promise<void> {
  await invoke("open_report_folder", { path });
}

export async function openReportFile(path: string): Promise<void> {
  await invoke("open_report_file", { path });
}

export async function openExternalUrl(url: string): Promise<void> {
  if (isTauri()) {
    await invoke("open_external_url", { url });
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

export async function launchVerifiedInstaller(path: string): Promise<void> {
  if (!isTauri()) return;
  await invoke("launch_verified_installer", { path });
}

let cached: Extract<BackendStatus, { state: "ready" }> | null = null;

async function connection() {
  if (cached) return cached;
  const status = await getBackendStatus();
  if (status.state !== "ready") {
    throw new ApiError(status.state === "failed" ? status.error : "The backend is still starting.");
  }
  cached = status;
  return status;
}

/** Forget the cached connection (the backend restarted and has a new port and token). */
export function resetConnection() {
  cached = null;
}

export async function apiFetch<T>(
  path: string,
  schema: z.ZodType<T>,
  init?: { method?: string; body?: unknown },
): Promise<T> {
  const conn = await connection();
  let response: Response;
  try {
    response = await fetch(`${conn.baseUrl}/api/v1${path}`, {
      method: init?.method ?? "GET",
      headers: {
        Authorization: `Bearer ${conn.token}`,
        ...(init?.body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
    });
  } catch {
    resetConnection();
    throw new ApiError("Cannot reach the backend. It may have stopped.");
  }
  if (!response.ok) {
    if (response.status === 401) resetConnection();
    let detail = "";
    try {
      const body: unknown = await response.json();
      if (body && typeof body === "object" && "detail" in body && typeof body.detail === "string") detail = body.detail;
    } catch {
      /* no JSON body */
    }
    throw new ApiError(detail || `Backend returned ${response.status}`, response.status);
  }
  if (response.status === 204) return schema.parse(undefined);
  return schema.parse(await response.json());
}

export async function apiFetchBlob(path: string): Promise<Blob> {
  const conn = await connection();
  let response: Response;
  try {
    response = await fetch(`${conn.baseUrl}/api/v1${path}`, {
      headers: { Authorization: `Bearer ${conn.token}` },
    });
  } catch {
    resetConnection();
    throw new ApiError("Cannot reach the backend. It may have stopped.");
  }
  if (!response.ok) {
    if (response.status === 401) resetConnection();
    throw new ApiError(`Backend returned ${response.status}`, response.status);
  }
  return response.blob();
}
