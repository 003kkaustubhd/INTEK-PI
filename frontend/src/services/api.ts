import { z } from "zod";
import { apiFetch } from "./backend";

export const HealthSchema = z.object({
  status: z.enum(["ok", "degraded"]),
  version: z.string(),
  uptime_seconds: z.number(),
  database: z.object({
    ok: z.boolean(),
    journal_mode: z.string(),
    schema_version: z.number(),
  }),
});
export type Health = z.infer<typeof HealthSchema>;

export const SettingsSchema = z.object({ offline_mode: z.boolean() });
export type AppSettings = z.infer<typeof SettingsSchema>;

export const OverviewSchema = z.object({
  counters: z.object({
    emails_imported: z.number(),
    files_imported: z.number(),
    documents_processed: z.number(),
    reports_generated: z.number(),
    scheduled_jobs: z.number(),
  }),
  gmail: z.object({ status: z.enum(["not_configured", "connected", "needs_reauth"]) }),
  offline_mode: z.boolean(),
  recent_activity: z.array(z.object({ ts: z.string(), kind: z.string(), message: z.string() })),
});
export type Overview = z.infer<typeof OverviewSchema>;

export const fetchHealth = () => apiFetch("/health", HealthSchema);
export const fetchSettings = () => apiFetch("/settings", SettingsSchema);
export const updateSettings = (patch: Partial<AppSettings>) =>
  apiFetch("/settings", SettingsSchema, { method: "PUT", body: patch });
export const fetchOverview = () => apiFetch("/overview", OverviewSchema);
