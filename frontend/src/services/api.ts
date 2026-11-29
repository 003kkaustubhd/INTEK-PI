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


// ---- Imports (M2) -------------------------------------------------------------------------
export const TableSummarySchema = z.object({
  name: z.string(),
  rows: z.number(),
  columns: z.number(),
  truncated: z.boolean(),
});
export const WarningSchema = z.object({ code: z.string(), message: z.string(), location: z.string().nullable() });
export const ImportedFileSchema = z.object({
  id: z.number(),
  display_name: z.string(),
  path: z.string(),
  kind: z.string().nullable(),
  size_bytes: z.number(),
  sha256: z.string(),
  status: z.enum(["imported", "rejected"]),
  imported_at: z.string(),
  tables: z.array(TableSummarySchema),
  warnings: z.array(WarningSchema),
  error_code: z.string().nullable(),
  error_message: z.string().nullable(),
  duplicate: z.boolean(),
});
export type ImportedFile = z.infer<typeof ImportedFileSchema>;

const Cell = z.union([z.string(), z.number(), z.boolean(), z.null()]);
export const PreviewSchema = z.object({
  file: ImportedFileSchema,
  tables: z.array(
    z.object({
      name: z.string(),
      rows: z.array(z.array(Cell)),
      row_count: z.number(),
      column_count: z.number(),
      truncated: z.boolean(),
      header_row_hint: z.number().nullable(),
      has_named_columns: z.boolean(),
    }),
  ),
  text_excerpt: z.string(),
  text_length: z.number(),
});
export type Preview = z.infer<typeof PreviewSchema>;

export const fetchImports = () => apiFetch("/imports", z.array(ImportedFileSchema));
export const importFile = (path: string) => apiFetch("/imports", ImportedFileSchema, { method: "POST", body: { path } });
export const fetchPreview = (id: number, rows = 50) => apiFetch(`/imports/${id}/preview?rows=${rows}`, PreviewSchema);
export const deleteImport = (id: number) => apiFetch(`/imports/${id}`, z.undefined(), { method: "DELETE" });