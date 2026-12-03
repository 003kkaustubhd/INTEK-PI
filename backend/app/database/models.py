"""ORM models (query side). The schema itself is created by app.database.migrations."""

from __future__ import annotations

from sqlalchemy import Float, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String)  # JSON-encoded
    updated_at: Mapped[str] = mapped_column(String)


class ActivityLog(Base):
    __tablename__ = "activity_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String)
    message: Mapped[str] = mapped_column(String)


class ImportedFile(Base):
    __tablename__ = "imported_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sha256: Mapped[str] = mapped_column(String, unique=True)
    path: Mapped[str] = mapped_column(String)
    display_name: Mapped[str] = mapped_column(String)
    kind: Mapped[str | None] = mapped_column(String, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String)
    imported_at: Mapped[str] = mapped_column(String)
    summary: Mapped[str] = mapped_column(String)  # JSON
    error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String, nullable=True)


class MappingProfile(Base):
    __tablename__ = "mapping_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    layout_key: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    header_row: Mapped[int] = mapped_column(Integer)
    headers_json: Mapped[str] = mapped_column(String)
    mapping_json: Mapped[str] = mapped_column(String)
    confidence_json: Mapped[str] = mapped_column(String)
    approved: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)


class KpiFormula(Base):
    __tablename__ = "kpi_formulas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String, unique=True)
    label: Mapped[str] = mapped_column(String)
    expression: Mapped[str] = mapped_column(String)
    unit: Mapped[str | None] = mapped_column(String, nullable=True)
    is_default: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[str] = mapped_column(String)


class KpiRecord(Base):
    __tablename__ = "kpi_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    import_id: Mapped[int] = mapped_column(Integer)
    source_file: Mapped[str] = mapped_column(String)
    source_table: Mapped[str] = mapped_column(String)
    source_row: Mapped[int] = mapped_column(Integer)
    employee_id: Mapped[str | None] = mapped_column(String, nullable=True)
    employee_name: Mapped[str | None] = mapped_column(String, nullable=True)
    canonical_employee_key: Mapped[str | None] = mapped_column(String, nullable=True)
    department: Mapped[str | None] = mapped_column(String, nullable=True)
    period: Mapped[str | None] = mapped_column(String, nullable=True)
    kpi_name: Mapped[str | None] = mapped_column(String, nullable=True)
    target: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String)
    rejection_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    kpi_values_json: Mapped[str] = mapped_column(String)


class CleaningLogEntry(Base):
    __tablename__ = "cleaning_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    import_id: Mapped[int] = mapped_column(Integer)
    source_file: Mapped[str] = mapped_column(String)
    source_table: Mapped[str] = mapped_column(String)
    source_row: Mapped[int] = mapped_column(Integer)
    field: Mapped[str] = mapped_column(String)
    raw_value: Mapped[str | None] = mapped_column(String, nullable=True)
    cleaned_value: Mapped[str | None] = mapped_column(String, nullable=True)
    rule: Mapped[str] = mapped_column(String)


class DataQualityIssueRow(Base):
    __tablename__ = "data_quality_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    import_id: Mapped[int] = mapped_column(Integer)
    source_file: Mapped[str] = mapped_column(String)
    source_table: Mapped[str] = mapped_column(String)
    source_row: Mapped[int] = mapped_column(Integer)
    severity: Mapped[str] = mapped_column(String)
    code: Mapped[str] = mapped_column(String)
    field: Mapped[str | None] = mapped_column(String, nullable=True)
    raw_value: Mapped[str | None] = mapped_column(String, nullable=True)
    message: Mapped[str] = mapped_column(String)


class MappingReviewRow(Base):
    __tablename__ = "mapping_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    import_id: Mapped[int] = mapped_column(Integer)
    source_file: Mapped[str] = mapped_column(String)
    source_table: Mapped[str] = mapped_column(String)
    layout_key: Mapped[str] = mapped_column(String)
    header_row: Mapped[int] = mapped_column(Integer)
    headers_json: Mapped[str] = mapped_column(String)
    suggested_mapping_json: Mapped[str] = mapped_column(String)
    confidence_json: Mapped[str] = mapped_column(String)
    sample_rows_json: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    reason: Mapped[str] = mapped_column(String)


class ReportTemplate(Base):
    __tablename__ = "report_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    title: Mapped[str] = mapped_column(String)
    branding_text: Mapped[str] = mapped_column(String)
    sheets_json: Mapped[str] = mapped_column(String)
    kpi_filter_json: Mapped[str] = mapped_column(String)
    include_bom: Mapped[int] = mapped_column(Integer, default=1)
    is_default: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[str] = mapped_column(String)


class ReportHistory(Base):
    __tablename__ = "report_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    template_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    template_name: Mapped[str] = mapped_column(String)
    format: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String)
    output_path: Mapped[str] = mapped_column(String)
    sha256: Mapped[str] = mapped_column(String)
    size_bytes: Mapped[int] = mapped_column(Integer)
    record_count: Mapped[int] = mapped_column(Integer)
    inputs_json: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)


class WatchedFolder(Base):
    __tablename__ = "watched_folders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    path: Mapped[str] = mapped_column(String, unique=True)
    label: Mapped[str] = mapped_column(String)
    recursive: Mapped[int] = mapped_column(Integer, default=1)
    enabled: Mapped[int] = mapped_column(Integer, default=1)
    include_extensions_json: Mapped[str] = mapped_column(String, default="[]")
    include_patterns_json: Mapped[str] = mapped_column(String, default="[]")
    exclude_patterns_json: Mapped[str] = mapped_column(String, default="[]")
    copy_to_storage: Mapped[int] = mapped_column(Integer, default=0)
    ignore_existing_before: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="active")
    last_error: Mapped[str | None] = mapped_column(String, nullable=True)
    last_scanned_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)


class WatchedFile(Base):
    __tablename__ = "watched_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    folder_id: Mapped[int] = mapped_column(Integer)
    path: Mapped[str] = mapped_column(String)
    stored_path: Mapped[str | None] = mapped_column(String, nullable=True)
    display_name: Mapped[str] = mapped_column(String)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    mtime_ns: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    previous_sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String)
    ignored: Mapped[int] = mapped_column(Integer, default=0)
    import_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String, nullable=True)
    first_seen_at: Mapped[str] = mapped_column(String)
    last_seen_at: Mapped[str] = mapped_column(String)
    processed_at: Mapped[str | None] = mapped_column(String, nullable=True)


class GmailDownload(Base):
    __tablename__ = "gmail_downloads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(String)
    thread_id: Mapped[str | None] = mapped_column(String, nullable=True)
    attachment_id: Mapped[str] = mapped_column(String)
    sender: Mapped[str | None] = mapped_column(String, nullable=True)
    subject: Mapped[str | None] = mapped_column(String, nullable=True)
    received_at: Mapped[str | None] = mapped_column(String, nullable=True)
    filename: Mapped[str] = mapped_column(String)
    mime_type: Mapped[str | None] = mapped_column(String, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    local_path: Mapped[str | None] = mapped_column(String, nullable=True)
    import_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String)
    error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)


class AutomationRecipe(Base):
    __tablename__ = "automation_recipes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String)
    version: Mapped[int] = mapped_column(Integer, default=1)
    enabled: Mapped[int] = mapped_column(Integer, default=1)
    paused_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    sources_json: Mapped[str] = mapped_column(String)
    processing_json: Mapped[str] = mapped_column(String)
    outputs_json: Mapped[str] = mapped_column(String)
    exports_json: Mapped[str] = mapped_column(String)
    triggers_json: Mapped[str] = mapped_column(String)
    notifications_json: Mapped[str] = mapped_column(String)
    last_run_at: Mapped[str | None] = mapped_column(String, nullable=True)
    last_success_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)


class AutomationRecipeVersion(Base):
    __tablename__ = "automation_recipe_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recipe_id: Mapped[int] = mapped_column(Integer)
    version: Mapped[int] = mapped_column(Integer)
    snapshot_json: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)


class AutomationRun(Base):
    __tablename__ = "automation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recipe_id: Mapped[int] = mapped_column(Integer)
    recipe_name: Mapped[str] = mapped_column(String)
    recipe_version: Mapped[int] = mapped_column(Integer)
    trigger_type: Mapped[str] = mapped_column(String)
    dry_run: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String)
    current_stage: Mapped[str] = mapped_column(String)
    stages_json: Mapped[str] = mapped_column(String)
    file_outcomes_json: Mapped[str] = mapped_column(String)
    outputs_json: Mapped[str] = mapped_column(String)
    export_results_json: Mapped[str] = mapped_column(String)
    logs_json: Mapped[str] = mapped_column(String)
    files_seen: Mapped[int] = mapped_column(Integer, default=0)
    files_processed: Mapped[int] = mapped_column(Integer, default=0)
    files_quarantined: Mapped[int] = mapped_column(Integer, default=0)
    files_failed: Mapped[int] = mapped_column(Integer, default=0)
    records_computed: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(String, nullable=True)
    started_at: Mapped[str] = mapped_column(String)
    finished_at: Mapped[str | None] = mapped_column(String, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)


class AutomationRunItem(Base):
    __tablename__ = "automation_run_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(Integer)
    recipe_id: Mapped[int] = mapped_column(Integer)
    recipe_version: Mapped[int] = mapped_column(Integer)
    item_key: Mapped[str] = mapped_column(String)
    source_kind: Mapped[str] = mapped_column(String)
    source_ref: Mapped[str] = mapped_column(String)
    sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    import_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)


class AutomationException(Base):
    __tablename__ = "automation_exceptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recipe_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String)
    severity: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="open")
    source_file: Mapped[str | None] = mapped_column(String, nullable=True)
    layout_key: Mapped[str | None] = mapped_column(String, nullable=True)
    import_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    review_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String)
    reason: Mapped[str] = mapped_column(String)
    action_hint: Mapped[str] = mapped_column(String, default="none")
    created_at: Mapped[str] = mapped_column(String)
    resolved_at: Mapped[str | None] = mapped_column(String, nullable=True)


class NotificationRow(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String)
    severity: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String)
    message: Mapped[str] = mapped_column(String)
    action_route: Mapped[str | None] = mapped_column(String, nullable=True)
    recipe_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    read: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(String)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeat"

    worker_id: Mapped[str] = mapped_column(String, primary_key=True)
    pid: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String)
    started_at: Mapped[str] = mapped_column(String)
    last_heartbeat_at: Mapped[str] = mapped_column(String)
    active_jobs: Mapped[int] = mapped_column(Integer, default=0)
    scheduled_jobs_json: Mapped[str] = mapped_column(String, default="[]")
    disk_free_mb: Mapped[int] = mapped_column(Integer, default=0)
    os_service_installed: Mapped[int] = mapped_column(Integer, default=0)


class ExportProfile(Base):
    __tablename__ = "export_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    destination_id: Mapped[str] = mapped_column(String)
    config_json: Mapped[str] = mapped_column(String)
    tables_json: Mapped[str] = mapped_column(String)
    excluded_fields_json: Mapped[str] = mapped_column(String, default="[]")
    anonymize_mode: Mapped[str] = mapped_column(String, default="none")
    auto_approve: Mapped[int] = mapped_column(Integer, default=0)
    approval_expiry_hours: Mapped[int] = mapped_column(Integer, default=72)
    last_remote_id: Mapped[str | None] = mapped_column(String, nullable=True)
    last_remote_url: Mapped[str | None] = mapped_column(String, nullable=True)
    last_exported_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)


class ExportApproval(Base):
    __tablename__ = "export_approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    profile_name: Mapped[str] = mapped_column(String)
    destination_id: Mapped[str] = mapped_column(String)
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String)  # awaiting_approval | approved | published | rejected | expired | superseded | failed
    payload_hash: Mapped[str] = mapped_column(String)
    preview_json: Mapped[str] = mapped_column(String)
    config_json: Mapped[str] = mapped_column(String)
    tables_json: Mapped[str] = mapped_column(String)
    excluded_fields_json: Mapped[str] = mapped_column(String)
    anonymize_mode: Mapped[str] = mapped_column(String)
    remote_id: Mapped[str | None] = mapped_column(String, nullable=True)
    remote_url: Mapped[str | None] = mapped_column(String, nullable=True)
    looker_url: Mapped[str | None] = mapped_column(String, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)
    expires_at: Mapped[str] = mapped_column(String)
    decided_at: Mapped[str | None] = mapped_column(String, nullable=True)


class ExportAuditLog(Base):
    __tablename__ = "export_audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String)  # export | approve | reject | unpublish | disconnect
    destination_id: Mapped[str] = mapped_column(String)
    profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    profile_name: Mapped[str] = mapped_column(String)
    fields_json: Mapped[str] = mapped_column(String)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    payload_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String)
    remote_id: Mapped[str | None] = mapped_column(String, nullable=True)
    remote_url: Mapped[str | None] = mapped_column(String, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String, nullable=True)