import { z } from "zod";
import { apiFetch, apiFetchBlob } from "./backend";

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

export const SettingsSchema = z.object({
  offline_mode: z.boolean(),
  auto_accept_mappings: z.boolean().default(false),
  mapping_confidence_threshold: z.number().default(0.8),
  no_retention_mode: z.boolean().default(false),
  record_file_hashes: z.boolean().default(true),
  record_job_history: z.boolean().default(true),
  reports_output_dir: z.string().default(""),
  onboarding_completed: z.boolean().default(true),
  looker_template_id: z.string().default(""),
  check_updates_on_launch: z.boolean().default(true),
});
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

// ---- Processing & KPI Analytics (M3) -------------------------------------------------------
export const RunSummarySchema = z.object({
  files_scanned: z.number(),
  documents_processed: z.number(),
  records_total: z.number(),
  records_valid: z.number(),
  records_flagged: z.number(),
  records_rejected: z.number(),
  reviews_pending: z.number(),
  cleaning_changes: z.number(),
  quality_issues: z.number(),
});
export type RunSummary = z.infer<typeof RunSummarySchema>;

export const MappingReviewSchema = z.object({
  id: z.number(),
  import_id: z.number(),
  source_file: z.string(),
  source_table: z.string(),
  layout_key: z.string(),
  header_row: z.number(),
  headers: z.array(z.string()),
  suggested_mapping: z.record(z.string(), z.string()),
  confidences: z.record(z.string(), z.number()),
  sample_rows: z.array(z.array(Cell)),
  status: z.string(),
  reason: z.string(),
});
export type MappingReview = z.infer<typeof MappingReviewSchema>;

export const MappingProfileSchema = z.object({
  id: z.number(),
  layout_key: z.string(),
  name: z.string(),
  header_row: z.number(),
  headers: z.array(z.string()),
  mapping: z.record(z.string(), z.string()),
  approved: z.boolean(),
  updated_at: z.string(),
});

export const ReviewsResponseSchema = z.object({
  canonical_fields: z.array(z.string()),
  reviews: z.array(MappingReviewSchema),
  profiles: z.array(MappingProfileSchema),
});
export type ReviewsResponse = z.infer<typeof ReviewsResponseSchema>;

export const CleaningLogSchema = z.object({
  id: z.number(),
  source_file: z.string(),
  source_table: z.string(),
  source_row: z.number(),
  field: z.string(),
  raw_value: z.string().nullable(),
  cleaned_value: z.string().nullable(),
  rule: z.string(),
});

export const QualityIssueSchema = z.object({
  id: z.number(),
  source_file: z.string(),
  source_table: z.string(),
  source_row: z.number(),
  severity: z.string(),
  code: z.string(),
  field: z.string().nullable(),
  raw_value: z.string().nullable(),
  message: z.string(),
});

export const FormulaValueSchema = z.object({
  value: z.number().nullable(),
  status: z.string(),
  note: z.string().nullable(),
});

export const KpiRecordSchema = z.object({
  id: z.number(),
  import_id: z.number(),
  source_file: z.string(),
  source_table: z.string(),
  source_row: z.number(),
  employee_id: z.string().nullable(),
  employee_name: z.string().nullable(),
  canonical_employee_key: z.string().nullable(),
  department: z.string().nullable(),
  period: z.string().nullable(),
  kpi_name: z.string().nullable(),
  target: z.number().nullable(),
  actual: z.number().nullable(),
  unit: z.string().nullable(),
  status: z.string(),
  rejection_reason: z.string().nullable(),
  kpi_values: z.record(z.string(), FormulaValueSchema),
});
export type KpiRecord = z.infer<typeof KpiRecordSchema>;

export const GroupSummarySchema = z.object({
  key: z.string(),
  label: z.string(),
  records: z.number(),
  avg_achievement_pct: z.number().nullable(),
  total_target: z.number().nullable(),
  total_actual: z.number().nullable(),
  flagged_or_rejected: z.number(),
});

export const AnalyticsSummarySchema = z.object({
  total_records: z.number(),
  valid_records: z.number(),
  flagged_records: z.number(),
  rejected_records: z.number(),
  distinct_employees: z.number(),
  distinct_departments: z.number(),
  avg_achievement_pct: z.number().nullable(),
  by_department: z.array(GroupSummarySchema),
  by_employee: z.array(GroupSummarySchema),
  by_kpi: z.array(GroupSummarySchema),
});
export type AnalyticsSummary = z.infer<typeof AnalyticsSummarySchema>;

export const FormulaSchema = z.object({
  key: z.string(),
  label: z.string(),
  expression: z.string(),
  unit: z.string().nullable(),
  is_default: z.boolean(),
  enabled: z.boolean(),
});
export type Formula = z.infer<typeof FormulaSchema>;

export const runProcessing = () => apiFetch("/processing/run", RunSummarySchema, { method: "POST" });
export const fetchReviews = () => apiFetch("/processing/reviews", ReviewsResponseSchema);
export const approveReview = (id: number, mapping: Record<string, string>, name?: string) =>
  apiFetch(`/processing/reviews/${id}/approve`, RunSummarySchema, { method: "POST", body: { mapping, name } });
export const fetchCleaningLog = () => apiFetch("/processing/cleaning-log?limit=200", z.array(CleaningLogSchema));
export const fetchQualityIssues = () => apiFetch("/processing/issues?limit=500", z.array(QualityIssueSchema));
export const fetchKpiRecords = () => apiFetch("/analytics/records?limit=500", z.array(KpiRecordSchema));
export const fetchAnalyticsSummary = () => apiFetch("/analytics/summary", AnalyticsSummarySchema);
export const fetchFormulas = () => apiFetch("/analytics/formulas", z.array(FormulaSchema));
export const saveFormula = (body: { key: string; label: string; expression: string; unit?: string | null; enabled?: boolean }) =>
  apiFetch("/analytics/formulas", FormulaSchema, { method: "POST", body });
export const deleteFormula = (key: string) => apiFetch(`/analytics/formulas/${key}`, z.undefined(), { method: "DELETE" });

// ---- Reports (M4) --------------------------------------------------------------------------
export const ReportTemplateSchema = z.object({
  id: z.number(),
  name: z.string(),
  title: z.string(),
  branding_text: z.string(),
  sheets: z.array(z.string()),
  kpi_filter: z.array(z.string()),
  include_bom: z.boolean(),
  is_default: z.boolean(),
  updated_at: z.string(),
});
export type ReportTemplate = z.infer<typeof ReportTemplateSchema>;

export const ReportHistorySchema = z.object({
  id: z.number(),
  template_id: z.number().nullable(),
  template_name: z.string(),
  format: z.enum(["xlsx", "csv", "pdf", "html"]),
  title: z.string(),
  output_path: z.string(),
  sha256: z.string(),
  size_bytes: z.number(),
  record_count: z.number(),
  inputs: z.array(z.string()),
  created_at: z.string(),
});
export type ReportHistory = z.infer<typeof ReportHistorySchema>;

export const fetchReportTemplates = () => apiFetch("/reports/templates", z.array(ReportTemplateSchema));
export const saveReportTemplate = (body: {
  name: string;
  title: string;
  branding_text?: string;
  sheets: string[];
  kpi_filter?: string[];
  include_bom?: boolean;
}) => apiFetch("/reports/templates", ReportTemplateSchema, { method: "POST", body });
export const deleteReportTemplate = (id: number) => apiFetch(`/reports/templates/${id}`, z.undefined(), { method: "DELETE" });
export const generateReport = (body: { format: "xlsx" | "csv" | "pdf" | "html"; template_id?: number; utf8_bom?: boolean }) =>
  apiFetch("/reports/generate", ReportHistorySchema, { method: "POST", body });
export const fetchReportHistory = () => apiFetch("/reports/history", z.array(ReportHistorySchema));
export const deleteReportHistory = (id: number) => apiFetch(`/reports/history/${id}`, z.undefined(), { method: "DELETE" });

// ---- Dashboards (M5) ----------------------------------------------------------------------
export const DashboardFilterOptionsSchema = z.object({
  periods: z.array(z.string()),
  departments: z.array(z.string()),
  employees: z.array(z.object({ key: z.string(), label: z.string() })),
  kpis: z.array(z.string()),
});

export const DashboardOverviewSchema = z.object({
  filters: z.object({
    period: z.string().nullable(),
    department: z.string().nullable(),
    employee: z.string().nullable(),
    kpi_name: z.string().nullable(),
  }),
  filter_options: DashboardFilterOptionsSchema,
  kpis: z.object({
    total_records: z.number(),
    valid_records: z.number(),
    flagged_records: z.number(),
    rejected_records: z.number(),
    distinct_employees: z.number(),
    distinct_departments: z.number(),
    distinct_kpis: z.number(),
    total_target: z.number(),
    total_actual: z.number(),
    total_variance: z.number(),
    avg_achievement_pct: z.number().nullable(),
    median_achievement_pct: z.number().nullable(),
    target_hit_rate_pct: z.number().nullable(),
  }),
  target_vs_actual: z.object({
    labels: z.array(z.string()),
    targets: z.array(z.number()),
    actuals: z.array(z.number()),
    avg_achievement: z.array(z.number().nullable()),
  }),
  employee_rankings: z.object({
    total_employees: z.number(),
    items: z.array(
      z.object({
        key: z.string(),
        label: z.string(),
        department: z.string(),
        records: z.number(),
        total_target: z.number(),
        total_actual: z.number(),
        avg_achievement_pct: z.number().nullable(),
        flagged: z.number(),
      }),
    ),
  }),
  department_comparison: z.array(
    z.object({
      department: z.string(),
      employees: z.number(),
      records: z.number(),
      total_target: z.number(),
      total_actual: z.number(),
      total_variance: z.number(),
      avg_achievement_pct: z.number().nullable(),
      flagged: z.number(),
    }),
  ),
  monthly_trends: z.object({
    months: z.array(z.string()),
    records: z.array(z.number()),
    total_target: z.array(z.number()),
    total_actual: z.array(z.number()),
    avg_achievement: z.array(z.number().nullable()),
  }),
  quarterly_comparison: z.object({
    quarters: z.array(z.string()),
    records: z.array(z.number()),
    total_target: z.array(z.number()),
    total_actual: z.array(z.number()),
    avg_achievement: z.array(z.number().nullable()),
  }),
  heatmap: z.object({
    x_labels: z.array(z.string()),
    y_labels: z.array(z.string()),
    z: z.array(z.array(z.number().nullable())),
    counts: z.array(z.array(z.number())),
  }),
  performance_distribution: z.object({
    bin_labels: z.array(z.string()),
    counts: z.array(z.number()),
    min_val: z.number().nullable(),
    max_val: z.number().nullable(),
    mean_val: z.number().nullable(),
    median_val: z.number().nullable(),
    total_scored: z.number(),
  }),
});
export type DashboardOverview = z.infer<typeof DashboardOverviewSchema>;

export const EmployeeDrilldownSchema = z.object({
  employee_key: z.string(),
  employee_id: z.string().nullable(),
  employee_name: z.string(),
  department: z.string(),
  summary: z.object({
    records: z.number(),
    valid: z.number(),
    flagged: z.number(),
    rejected: z.number(),
    total_target: z.number(),
    total_actual: z.number(),
    total_variance: z.number(),
    avg_achievement_pct: z.number().nullable(),
  }),
  monthly_trend: z.object({
    months: z.array(z.string()),
    total_target: z.array(z.number()),
    total_actual: z.array(z.number()),
    avg_achievement: z.array(z.number().nullable()),
  }),
  by_kpi: z.array(
    z.object({
      kpi_name: z.string(),
      records: z.number(),
      total_target: z.number(),
      total_actual: z.number(),
      avg_achievement_pct: z.number().nullable(),
    }),
  ),
  records: z.array(
    z.object({
      period: z.string().nullable(),
      kpi_name: z.string().nullable(),
      department: z.string().nullable(),
      target: z.number().nullable(),
      actual: z.number().nullable(),
      unit: z.string().nullable(),
      achievement_pct: z.number().nullable(),
      variance: z.number().nullable(),
      status: z.string(),
      source_file: z.string(),
      source_row: z.number(),
    }),
  ),
});
export type EmployeeDrilldown = z.infer<typeof EmployeeDrilldownSchema>;

export interface DashboardFilterParams {
  period?: string;
  department?: string;
  employee?: string;
  kpi_name?: string;
}

function dashboardQuery(filters?: DashboardFilterParams): string {
  const qs = new URLSearchParams();
  if (filters?.period) qs.set("period", filters.period);
  if (filters?.department) qs.set("department", filters.department);
  if (filters?.employee) qs.set("employee", filters.employee);
  if (filters?.kpi_name) qs.set("kpi_name", filters.kpi_name);
  const str = qs.toString();
  return str ? `?${str}` : "";
}

export const fetchDashboardOverview = (filters?: DashboardFilterParams) =>
  apiFetch(`/dashboards/overview${dashboardQuery(filters)}`, DashboardOverviewSchema);

export const fetchEmployeeDrilldown = (employeeKey: string, filters?: Omit<DashboardFilterParams, "employee">) =>
  apiFetch(`/dashboards/employee/${encodeURIComponent(employeeKey)}${dashboardQuery(filters)}`, EmployeeDrilldownSchema);

export const fetchDashboardCsvBlob = (filters?: DashboardFilterParams) =>
  apiFetchBlob(`/dashboards/export-csv${dashboardQuery(filters)}`);

export const exportStandaloneHtmlDashboard = (body: {
  period?: string | null;
  department?: string | null;
  employee?: string | null;
  kpi_name?: string | null;
  title?: string;
  theme?: "light" | "dark";
}) => apiFetch("/dashboards/export-html", ReportHistorySchema, { method: "POST", body });

// ---- Watched Folders (M6A) ----------------------------------------------------------------
export const WatchedFolderSchema = z.object({
  id: z.number(),
  path: z.string(),
  label: z.string(),
  recursive: z.boolean(),
  enabled: z.boolean(),
  include_extensions: z.array(z.string()),
  include_patterns: z.array(z.string()),
  exclude_patterns: z.array(z.string()),
  copy_to_storage: z.boolean(),
  ignore_existing_before: z.string().nullable().optional(),
  status: z.string(),
  last_error: z.string().nullable(),
  last_scanned_at: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
  total_files: z.number(),
  pending_files: z.number(),
  processed_files: z.number(),
});
export type WatchedFolder = z.infer<typeof WatchedFolderSchema>;

export const WatchedFileSchema = z.object({
  id: z.number(),
  folder_id: z.number(),
  path: z.string(),
  stored_path: z.string().nullable(),
  display_name: z.string(),
  size_bytes: z.number(),
  mtime_ns: z.number(),
  sha256: z.string().nullable(),
  previous_sha256: z.string().nullable(),
  status: z.string(),
  ignored: z.boolean(),
  import_id: z.number().nullable(),
  error_code: z.string().nullable(),
  error_message: z.string().nullable(),
  first_seen_at: z.string(),
  last_seen_at: z.string(),
  processed_at: z.string().nullable(),
});
export type WatchedFile = z.infer<typeof WatchedFileSchema>;

export const ProcessWatchedFileResultSchema = z.object({
  file: WatchedFileSchema,
  import_id: z.number().nullable(),
  status: z.string(),
});

export const fetchWatchedFolders = () => apiFetch("/watched-folders", z.array(WatchedFolderSchema));

export const createWatchedFolder = (body: {
  path: string;
  label?: string;
  recursive?: boolean;
  enabled?: boolean;
  include_extensions?: string[];
  include_patterns?: string[];
  exclude_patterns?: string[];
  copy_to_storage?: boolean;
  watch_new_only?: boolean;
}) => apiFetch("/watched-folders", WatchedFolderSchema, { method: "POST", body });

export const updateWatchedFolder = (
  id: number,
  body: {
    label?: string;
    recursive?: boolean;
    enabled?: boolean;
    include_extensions?: string[];
    include_patterns?: string[];
    exclude_patterns?: string[];
    copy_to_storage?: boolean;
  },
) => apiFetch(`/watched-folders/${id}`, WatchedFolderSchema, { method: "PATCH", body });

export const deleteWatchedFolder = (id: number) =>
  apiFetch(`/watched-folders/${id}`, z.undefined(), { method: "DELETE" });

export const rescanAllWatchedFolders = () =>
  apiFetch("/watched-folders/rescan", z.object({ folders_scanned: z.number() }), { method: "POST" });

export const rescanWatchedFolder = (id: number) =>
  apiFetch(`/watched-folders/${id}/rescan`, z.object({ folder_id: z.number() }), { method: "POST" });

export const fetchWatchedFiles = (params?: { folder_id?: number; status?: string }) => {
  const qs = new URLSearchParams();
  if (params?.folder_id !== undefined) qs.set("folder_id", String(params.folder_id));
  if (params?.status) qs.set("status", params.status);
  const s = qs.toString();
  return apiFetch(`/watched-folders/files${s ? `?${s}` : ""}`, z.array(WatchedFileSchema));
};

export const processWatchedFile = (id: number) =>
  apiFetch(`/watched-folders/files/${id}/process`, ProcessWatchedFileResultSchema, { method: "POST" });

export const processPendingWatchedFiles = () =>
  apiFetch(
    "/watched-folders/files/process-pending",
    z.object({ processed: z.number(), duplicate: z.number(), needs_review: z.number(), failed: z.number() }),
    { method: "POST" },
  );

export const setWatchedFileIgnored = (id: number, ignored: boolean) =>
  apiFetch(`/watched-folders/files/${id}/ignore`, WatchedFileSchema, { method: "POST", body: { ignored } });

// ---- Gmail Connector (M6B) ----------------------------------------------------------------
export const GmailStatusSchema = z.object({
  status: z.enum(["not_configured", "connected", "needs_reauth"]),
  has_client_config: z.boolean(),
  client_id_hint: z.string().nullable(),
  account_email: z.string().nullable(),
  scopes: z.array(z.string()),
  reauth_reason: z.string().nullable(),
  offline_mode: z.boolean(),
});
export type GmailStatus = z.infer<typeof GmailStatusSchema>;

export const GmailAttachmentInfoSchema = z.object({
  attachment_id: z.string(),
  filename: z.string(),
  mime_type: z.string(),
  size_bytes: z.number(),
  supported: z.boolean(),
});
export type GmailAttachmentInfo = z.infer<typeof GmailAttachmentInfoSchema>;

export const GmailMessageSchema = z.object({
  message_id: z.string(),
  thread_id: z.string().nullable(),
  sender: z.string(),
  subject: z.string(),
  received_at: z.string(),
  snippet: z.string(),
  attachments: z.array(GmailAttachmentInfoSchema),
});
export type GmailMessage = z.infer<typeof GmailMessageSchema>;

export const GmailSearchResultSchema = z.object({
  query: z.string(),
  messages: z.array(GmailMessageSchema),
  next_page_token: z.string().nullable(),
  result_size_estimate: z.number(),
});
export type GmailSearchResult = z.infer<typeof GmailSearchResultSchema>;

export const GmailDownloadSchema = z.object({
  id: z.number(),
  message_id: z.string(),
  thread_id: z.string().nullable(),
  attachment_id: z.string(),
  sender: z.string().nullable(),
  subject: z.string().nullable(),
  received_at: z.string().nullable(),
  filename: z.string(),
  mime_type: z.string().nullable(),
  size_bytes: z.number(),
  sha256: z.string().nullable(),
  local_path: z.string().nullable(),
  import_id: z.number().nullable(),
  status: z.string(),
  error_code: z.string().nullable(),
  error_message: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
});
export type GmailDownload = z.infer<typeof GmailDownloadSchema>;

export const fetchGmailStatus = () => apiFetch("/gmail/status", GmailStatusSchema);

export const saveGmailClientConfig = (client_config_json: string) =>
  apiFetch("/gmail/client-config", GmailStatusSchema, { method: "POST", body: { client_config_json } });

export const connectGmail = () => apiFetch("/gmail/connect", GmailStatusSchema, { method: "POST" });

export const disconnectGmail = (clearClientConfig = false) =>
  apiFetch(`/gmail/disconnect?clear_client_config=${clearClientConfig ? "true" : "false"}`, GmailStatusSchema, {
    method: "POST",
  });

export const searchGmail = (body: {
  sender?: string;
  subject?: string;
  keywords?: string;
  date_from?: string;
  date_to?: string;
  has_attachment?: boolean;
  filename?: string;
  raw_query?: string;
  page_token?: string | null;
  max_results?: number;
}) => apiFetch("/gmail/search", GmailSearchResultSchema, { method: "POST", body });

export const downloadGmailAttachments = (body: {
  items: Array<{
    message_id: string;
    attachment_id: string;
    filename: string;
    mime_type?: string | null;
    size_bytes?: number;
    thread_id?: string | null;
    sender?: string | null;
    subject?: string | null;
    received_at?: string | null;
  }>;
  auto_ingest?: boolean;
}) => apiFetch("/gmail/download", z.array(GmailDownloadSchema), { method: "POST", body });

export const fetchGmailHistory = () => apiFetch("/gmail/history", z.array(GmailDownloadSchema));

export const ingestGmailDownload = (id: number) =>
  apiFetch(`/gmail/history/${id}/ingest`, GmailDownloadSchema, { method: "POST" });

// ---- Automation (M7) ----------------------------------------------------------------------
export const AutomationRecipeSchema = z.object({
  id: z.number(),
  name: z.string(),
  version: z.number(),
  enabled: z.boolean(),
  paused_reason: z.string().nullable(),
  sources: z.record(z.string(), z.unknown()),
  processing: z.record(z.string(), z.unknown()),
  outputs: z.record(z.string(), z.unknown()),
  exports: z.record(z.string(), z.unknown()),
  triggers: z.record(z.string(), z.unknown()),
  notifications: z.record(z.string(), z.unknown()),
  last_run_at: z.string().nullable(),
  last_success_at: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
});
export type AutomationRecipe = z.infer<typeof AutomationRecipeSchema>;

export const AutomationRunSchema = z.object({
  id: z.number(),
  recipe_id: z.number(),
  recipe_name: z.string(),
  recipe_version: z.number(),
  trigger_type: z.string(),
  dry_run: z.boolean(),
  status: z.string(),
  current_stage: z.string(),
  stages: z.record(z.string(), z.any()),
  file_outcomes: z.array(z.record(z.string(), z.unknown())),
  outputs: z.array(z.record(z.string(), z.unknown())),
  export_results: z.array(z.record(z.string(), z.unknown())),
  logs: z.array(z.string()),
  files_seen: z.number(),
  files_processed: z.number(),
  files_quarantined: z.number(),
  files_failed: z.number(),
  records_computed: z.number(),
  error_message: z.string().nullable(),
  started_at: z.string(),
  finished_at: z.string().nullable(),
  duration_ms: z.number(),
});
export type AutomationRun = z.infer<typeof AutomationRunSchema>;

export const AutomationExceptionSchema = z.object({
  id: z.number(),
  recipe_id: z.number().nullable(),
  run_id: z.number().nullable(),
  kind: z.string(),
  severity: z.string(),
  status: z.string(),
  source_file: z.string().nullable(),
  layout_key: z.string().nullable(),
  import_id: z.number().nullable(),
  review_id: z.number().nullable(),
  title: z.string(),
  reason: z.string(),
  action_hint: z.string(),
  created_at: z.string(),
  resolved_at: z.string().nullable(),
});
export type AutomationException = z.infer<typeof AutomationExceptionSchema>;

export const NotificationItemSchema = z.object({
  id: z.number(),
  kind: z.string(),
  severity: z.string(),
  title: z.string(),
  message: z.string(),
  action_route: z.string().nullable(),
  recipe_id: z.number().nullable(),
  run_id: z.number().nullable(),
  read: z.boolean(),
  created_at: z.string(),
});
export type NotificationItem = z.infer<typeof NotificationItemSchema>;

export const WorkerHealthSchema = z.object({
  status: z.string(),
  pid: z.number().nullable(),
  started_at: z.string().nullable(),
  last_heartbeat_at: z.string().nullable(),
  active_jobs: z.number(),
  scheduled_jobs: z.array(z.object({ job_id: z.string(), next_run_at: z.string().nullable() })),
  disk_free_mb: z.number(),
  os_service_installed: z.boolean(),
});
export type WorkerHealth = z.infer<typeof WorkerHealthSchema>;

export const WizardSampleSchema = z.object({
  message_id: z.string(),
  filename: z.string(),
  table_name: z.string(),
  layout_key: z.string(),
  header_row: z.number(),
  headers: z.array(z.string()),
  suggested_mapping: z.record(z.string(), z.string()),
  confidences: z.record(z.string(), z.number()),
  overall_confidence: z.number(),
  sample_rows: z.array(z.array(z.unknown())),
  kpi_preview: z.array(z.record(z.string(), z.unknown())),
});
export type WizardSample = z.infer<typeof WizardSampleSchema>;

export const WizardDiscoverResponseSchema = z.object({
  samples: z.array(WizardSampleSchema),
  canonical_fields: z.array(z.string()).optional(),
  message: z.string().optional(),
});

export const fetchAutomationRecipes = () => apiFetch("/automation/recipes", z.array(AutomationRecipeSchema));
export const updateAutomationRecipe = (id: number, body: Record<string, unknown>) =>
  apiFetch(`/automation/recipes/${id}`, AutomationRecipeSchema, { method: "PATCH", body });
export const deleteAutomationRecipe = (id: number) =>
  apiFetch(`/automation/recipes/${id}`, z.undefined(), { method: "DELETE" });
export const runAutomationRecipe = (id: number, dry_run = false) =>
  apiFetch(`/automation/recipes/${id}/run`, AutomationRunSchema, { method: "POST", body: { dry_run } });
export const fetchAutomationRuns = () => apiFetch("/automation/runs", z.array(AutomationRunSchema));
export const fetchAutomationExceptions = (status = "open") =>
  apiFetch(`/automation/exceptions?status=${encodeURIComponent(status)}`, z.array(AutomationExceptionSchema));
export const resolveAutomationException = (id: number, status: "resolved" | "dismissed") =>
  apiFetch(`/automation/exceptions/${id}/resolve`, AutomationExceptionSchema, { method: "POST", body: { status } });
export const fetchNotifications = () => apiFetch("/automation/notifications", z.array(NotificationItemSchema));
export const markAllNotificationsRead = () =>
  apiFetch("/automation/notifications/read-all", z.object({ marked: z.number() }), { method: "POST" });
export const fetchWorkerHealth = () => apiFetch("/automation/worker", WorkerHealthSchema);
export const installWorkerService = () =>
  apiFetch("/automation/worker/install-service", z.object({ installed: z.boolean(), message: z.string() }), { method: "POST" });
export const uninstallWorkerService = () =>
  apiFetch("/automation/worker/uninstall-service", z.object({ installed: z.boolean(), message: z.string() }), { method: "POST" });
export const wizardDiscover = (body: {
  senders: string[];
  subject_keywords?: string;
  attachment_types: string[];
  filename_pattern?: string;
}) => apiFetch("/automation/wizard/discover", WizardDiscoverResponseSchema, { method: "POST", body });
export const wizardComplete = (body: {
  name?: string;
  senders: string[];
  subject_keywords?: string;
  attachment_types: string[];
  filename_pattern?: string;
  timezone: string;
  approved_mappings: Array<{
    layout_key: string;
    header_row: number;
    headers: string[];
    mapping: Record<string, string>;
    confidences: Record<string, number>;
  }>;
  register_worker?: boolean;
}) =>
  apiFetch(
    "/automation/wizard/complete",
    z.object({ recipe: AutomationRecipeSchema, worker_registered: z.boolean(), worker_message: z.string() }),
    { method: "POST", body },
  );

// ---- Export Destinations (M8A) ------------------------------------------------------------
export const ExportDestinationSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string(),
  group: z.enum(["local", "cloud"]),
  requires_internet: z.boolean(),
  requires_approval: z.boolean(),
  auth_type: z.enum(["none", "google_oauth"]),
  supports_delete: z.boolean(),
  supports_live_refresh: z.boolean(),
  status: z.object({
    available: z.boolean(),
    reason: z.string().nullable(),
    connected: z.boolean(),
    account_email: z.string().nullable(),
  }),
});
export type ExportDestinationInfo = z.infer<typeof ExportDestinationSchema>;

export const ExportPreviewSchema = z.object({
  destination_id: z.string(),
  destination_name: z.string(),
  group: z.enum(["local", "cloud"]),
  requires_approval: z.boolean(),
  target_summary: z.string(),
  remote_storage_note: z.string(),
  tables: z.array(
    z.object({
      name: z.string(),
      columns: z.array(z.string()),
      row_count: z.number(),
      sample_rows: z.array(z.array(z.unknown())),
    }),
  ),
  total_rows: z.number(),
  fields_included: z.array(z.string()),
  excluded_fields: z.array(z.string()),
  anonymize_mode: z.string(),
  payload_hash: z.string(),
});
export type ExportPreview = z.infer<typeof ExportPreviewSchema>;

export const ExportResultSchema = z.object({
  destination_id: z.string(),
  status: z.string(),
  remote_id: z.string().nullable(),
  remote_url: z.string().nullable(),
  looker_url: z.string().nullable(),
  local_paths: z.array(z.string()),
  row_count: z.number(),
  payload_hash: z.string().nullable(),
  error_message: z.string().nullable(),
});
export type ExportResult = z.infer<typeof ExportResultSchema>;

export const ExportProfileSchema = z.object({
  id: z.number(),
  name: z.string(),
  destination_id: z.string(),
  config: z.record(z.string(), z.unknown()),
  tables: z.array(z.string()),
  excluded_fields: z.array(z.string()),
  anonymize_mode: z.string(),
  auto_approve: z.boolean(),
  approval_expiry_hours: z.number(),
  last_remote_id: z.string().nullable(),
  last_remote_url: z.string().nullable(),
  last_exported_at: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
});
export type ExportProfile = z.infer<typeof ExportProfileSchema>;

export const ExportApprovalSchema = z.object({
  id: z.number(),
  profile_id: z.number().nullable(),
  profile_name: z.string(),
  destination_id: z.string(),
  run_id: z.number().nullable(),
  status: z.string(),
  payload_hash: z.string(),
  preview: ExportPreviewSchema,
  remote_id: z.string().nullable(),
  remote_url: z.string().nullable(),
  looker_url: z.string().nullable(),
  error_message: z.string().nullable(),
  created_at: z.string(),
  expires_at: z.string(),
  decided_at: z.string().nullable(),
});
export type ExportApproval = z.infer<typeof ExportApprovalSchema>;

export const ExportAuditSchema = z.object({
  id: z.number(),
  ts: z.string(),
  action: z.string(),
  destination_id: z.string(),
  profile_id: z.number().nullable(),
  profile_name: z.string(),
  fields: z.array(z.string()),
  row_count: z.number(),
  payload_hash: z.string().nullable(),
  status: z.string(),
  remote_id: z.string().nullable(),
  remote_url: z.string().nullable(),
  error_message: z.string().nullable(),
});
export type ExportAudit = z.infer<typeof ExportAuditSchema>;

export const GoogleExportStatusSchema = z.object({
  connected: z.boolean(),
  has_client_config: z.boolean(),
  account_email: z.string().nullable(),
  scopes: z.array(z.string()),
  offline_mode: z.boolean(),
});

export const fetchExportDestinations = () => apiFetch("/exports/destinations", z.array(ExportDestinationSchema));
export const fetchGoogleExportStatus = () => apiFetch("/exports/google/status", GoogleExportStatusSchema);
export const saveGoogleExportClientConfig = (client_config_json: string) =>
  apiFetch("/exports/google/client-config", GoogleExportStatusSchema, { method: "POST", body: { client_config_json } });
export const connectGoogleExport = () => apiFetch("/exports/google/connect", GoogleExportStatusSchema, { method: "POST" });
export const disconnectGoogleExport = () => apiFetch("/exports/google/disconnect", GoogleExportStatusSchema, { method: "POST" });
export const fetchExportProfiles = () => apiFetch("/exports/profiles", z.array(ExportProfileSchema));
export const createExportProfile = (body: Record<string, unknown>) =>
  apiFetch("/exports/profiles", ExportProfileSchema, { method: "POST", body });
export const deleteExportProfile = (id: number) => apiFetch(`/exports/profiles/${id}`, z.undefined(), { method: "DELETE" });
export const unpublishExportProfile = (id: number) =>
  apiFetch(`/exports/profiles/${id}/unpublish`, z.object({ unpublished: z.boolean(), message: z.string() }), { method: "POST" });
export const previewExport = (body: Record<string, unknown>) =>
  apiFetch("/exports/preview", ExportPreviewSchema, { method: "POST", body });
export const executeExport = (body: Record<string, unknown>) =>
  apiFetch("/exports/execute", ExportResultSchema, { method: "POST", body });
export const fetchExportApprovals = (status = "awaiting_approval") =>
  apiFetch(`/exports/approvals?status=${encodeURIComponent(status)}`, z.array(ExportApprovalSchema));
export const approveExportRequest = (id: number) =>
  apiFetch(`/exports/approvals/${id}/approve`, ExportApprovalSchema, { method: "POST" });
export const rejectExportRequest = (id: number) =>
  apiFetch(`/exports/approvals/${id}/reject`, ExportApprovalSchema, { method: "POST" });
export const fetchExportAudit = () => apiFetch("/exports/audit", z.array(ExportAuditSchema));

// ---- Privacy, Storage & Retention (M8B) ---------------------------------------------------
export const StorageInventorySchema = z.object({
  data_dir: z.string(),
  db_path: z.string(),
  db_size_bytes: z.number(),
  reports_dir: z.string(),
  reports_size_bytes: z.number(),
  reports_file_count: z.number(),
  logs_dir: z.string(),
  logs_size_bytes: z.number(),
  attachments_dir: z.string(),
  attachments_size_bytes: z.number(),
  attachments_file_count: z.number(),
  bi_exports_size_bytes: z.number(),
  permissions_hardened: z.boolean(),
  counts: z.record(z.string(), z.number()),
  processed_files: z.array(
    z.object({
      import_id: z.number(),
      source_file: z.string(),
      records: z.number(),
    }),
  ),
});
export type StorageInventory = z.infer<typeof StorageInventorySchema>;

export const fetchStorageInventory = () => apiFetch("/privacy/storage", StorageInventorySchema);
export const deleteProcessedForFile = (importId: number) =>
  apiFetch(`/privacy/processed/file/${importId}`, z.object({ deleted_import_id: z.number(), kpi_records_deleted: z.number() }), {
    method: "DELETE",
  });
export const deleteAllProcessed = () =>
  apiFetch("/privacy/processed", z.object({ kpi_records_deleted: z.number() }), { method: "DELETE" });
export const deleteAllReports = () =>
  apiFetch("/privacy/reports", z.object({ report_history_deleted: z.number(), files_removed: z.number() }), { method: "DELETE" });
export const deleteAllLogs = () =>
  apiFetch("/privacy/logs", z.object({ activity_logs_deleted: z.number(), log_files_cleared: z.number() }), { method: "DELETE" });
export const deleteEverything = () =>
  apiFetch(
    "/privacy/everything",
    z.object({ status: z.string(), files_removed: z.number(), log_files_cleared: z.number() }),
    { method: "DELETE", body: { confirm: "DELETE EVERYTHING" } },
  );
export const fetchDiagnosticBundle = () => apiFetch("/privacy/diagnostics", z.record(z.string(), z.unknown()));

// ---- Pluggable Email Sources (v1.1: Microsoft 365 + Read-Only IMAP) ------------------------
export const EmailSourcesStatusSchema = z.object({
  offline_mode: z.boolean(),
  microsoft365: z.object({
    provider: z.string(),
    has_client_config: z.boolean(),
    connected: z.boolean(),
    account_email: z.string().nullable(),
    tenant_id: z.string(),
    offline_mode: z.boolean(),
  }),
  imap: z.object({
    provider: z.string(),
    connected: z.boolean(),
    account_email: z.string().nullable(),
    host: z.string().nullable(),
    port: z.number(),
    mailbox: z.string(),
    offline_mode: z.boolean(),
  }),
});
export type EmailSourcesStatus = z.infer<typeof EmailSourcesStatusSchema>;

export const GenericEmailSearchSchema = z.object({
  provider: z.string(),
  messages: z.array(
    z.object({
      provider: z.string(),
      message_id: z.string(),
      sender: z.string(),
      subject: z.string(),
      received_at: z.string(),
      snippet: z.string().default(""),
      attachments: z.array(
        z.object({
          attachment_id: z.string(),
          filename: z.string(),
          mime_type: z.string(),
          size_bytes: z.number(),
          supported: z.boolean(),
        }),
      ),
    }),
  ),
  next_page_token: z.string().nullable().optional(),
});
export type GenericEmailSearch = z.infer<typeof GenericEmailSearchSchema>;

export const fetchEmailSourcesStatus = () => apiFetch("/email-sources/status", EmailSourcesStatusSchema);
export const connectImapSource = (body: { host: string; port: number; email: string; app_password: string; mailbox?: string }) =>
  apiFetch("/email-sources/imap/connect", z.record(z.string(), z.unknown()), { method: "POST", body });
export const searchImapSource = (body: { sender?: string; subject?: string; max_results?: number }) =>
  apiFetch("/email-sources/imap/search", GenericEmailSearchSchema, { method: "POST", body });
export const downloadImapAttachments = (body: { targets: Record<string, string>[]; auto_ingest?: boolean }) =>
  apiFetch("/email-sources/imap/download", z.array(z.record(z.string(), z.unknown())), { method: "POST", body });
export const disconnectImapSource = () =>
  apiFetch("/email-sources/imap/disconnect", z.record(z.string(), z.unknown()), { method: "POST" });

export const saveMicrosoftConfig = (body: { client_id: string; tenant_id?: string }) =>
  apiFetch("/email-sources/microsoft/config", z.record(z.string(), z.unknown()), { method: "POST", body });
export const connectMicrosoftSource = () =>
  apiFetch("/email-sources/microsoft/connect", z.record(z.string(), z.unknown()), { method: "POST" });
export const searchMicrosoftSource = (body: { sender?: string; subject?: string; max_results?: number }) =>
  apiFetch("/email-sources/microsoft/search", GenericEmailSearchSchema, { method: "POST", body });
export const downloadMicrosoftAttachments = (body: { targets: Record<string, string>[]; auto_ingest?: boolean }) =>
  apiFetch("/email-sources/microsoft/download", z.array(z.record(z.string(), z.unknown())), { method: "POST", body });
export const disconnectMicrosoftSource = () =>
  apiFetch("/email-sources/microsoft/disconnect", z.record(z.string(), z.unknown()), { method: "POST" });

// ---- In-App Updates (Check + SHA-256 Verified Download) ------------------------------------
export const UpdateCheckSchema = z.object({
  current_version: z.string(),
  latest_version: z.string(),
  tag_name: z.string(),
  update_available: z.boolean(),
  release_notes: z.string().default(""),
  published_at: z.string().nullable().optional(),
  asset_name: z.string().nullable().optional(),
  asset_size_bytes: z.number().default(0),
  asset_url: z.string().nullable().optional(),
  checksums_url: z.string().nullable().optional(),
});
export type UpdateCheck = z.infer<typeof UpdateCheckSchema>;

export const UpdateDownloadSchema = z.object({
  installer_path: z.string(),
  asset_name: z.string(),
  size_bytes: z.number(),
  sha256: z.string(),
  verified: z.boolean(),
  version: z.string(),
});
export type UpdateDownload = z.infer<typeof UpdateDownloadSchema>;

export const checkForUpdates = () => apiFetch("/updates/check", UpdateCheckSchema);
export const downloadVerifiedUpdate = (body: {
  asset_name: string;
  asset_url: string;
  checksums_url: string;
  version: string;
}) => apiFetch("/updates/download", UpdateDownloadSchema, { method: "POST", body });
