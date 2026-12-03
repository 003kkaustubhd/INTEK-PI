"""Versioned schema migrations using SQLite's PRAGMA user_version.

Add a new function to MIGRATIONS to change the schema; never edit an applied one.
Safe if the backend and the worker start at the same time: the migration runs inside
BEGIN IMMEDIATE, so one process waits for the other (busy_timeout) and then sees the
new version and skips.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from sqlalchemy import Connection, Engine

log = logging.getLogger("kpi.db")


def _v1_initial(conn: Connection) -> None:
    conn.exec_driver_sql(
        "CREATE TABLE app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE activity_log ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " ts TEXT NOT NULL,"
        " kind TEXT NOT NULL,"
        " message TEXT NOT NULL)"  # never put employee data or secrets here
    )

def _v2_imported_files(conn: Connection) -> None:
    conn.exec_driver_sql(
        "CREATE TABLE imported_files ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " sha256 TEXT NOT NULL UNIQUE,"  # duplicate detection: same content is imported once
        " path TEXT NOT NULL,"  # reference only: the original is never copied, moved or modified
        " display_name TEXT NOT NULL,"
        " kind TEXT,"
        " size_bytes INTEGER NOT NULL,"
        " status TEXT NOT NULL,"  # imported | rejected
        " imported_at TEXT NOT NULL,"
        " summary TEXT NOT NULL,"  # JSON: table names/shapes and warning codes; never cell values
        " error_code TEXT,"
        " error_message TEXT)"
    )


def _v3_kpi_engine(conn: Connection) -> None:
    conn.exec_driver_sql(
        "CREATE TABLE mapping_profiles ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " layout_key TEXT NOT NULL UNIQUE,"
        " name TEXT NOT NULL,"
        " header_row INTEGER NOT NULL,"
        " headers_json TEXT NOT NULL,"
        " mapping_json TEXT NOT NULL,"
        " confidence_json TEXT NOT NULL,"
        " approved INTEGER NOT NULL DEFAULT 1,"
        " created_at TEXT NOT NULL,"
        " updated_at TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE kpi_formulas ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " key TEXT NOT NULL UNIQUE,"
        " label TEXT NOT NULL,"
        " expression TEXT NOT NULL,"
        " unit TEXT,"
        " is_default INTEGER NOT NULL DEFAULT 0,"
        " enabled INTEGER NOT NULL DEFAULT 1,"
        " updated_at TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE kpi_records ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " import_id INTEGER NOT NULL,"
        " source_file TEXT NOT NULL,"
        " source_table TEXT NOT NULL,"
        " source_row INTEGER NOT NULL,"
        " employee_id TEXT,"
        " employee_name TEXT,"
        " canonical_employee_key TEXT,"
        " department TEXT,"
        " period TEXT,"
        " kpi_name TEXT,"
        " target REAL,"
        " actual REAL,"
        " unit TEXT,"
        " status TEXT NOT NULL,"
        " rejection_reason TEXT,"
        " kpi_values_json TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE cleaning_logs ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " import_id INTEGER NOT NULL,"
        " source_file TEXT NOT NULL,"
        " source_table TEXT NOT NULL,"
        " source_row INTEGER NOT NULL,"
        " field TEXT NOT NULL,"
        " raw_value TEXT,"
        " cleaned_value TEXT,"
        " rule TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE data_quality_issues ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " import_id INTEGER NOT NULL,"
        " source_file TEXT NOT NULL,"
        " source_table TEXT NOT NULL,"
        " source_row INTEGER NOT NULL,"
        " severity TEXT NOT NULL,"
        " code TEXT NOT NULL,"
        " field TEXT,"
        " raw_value TEXT,"
        " message TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE mapping_reviews ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " import_id INTEGER NOT NULL,"
        " source_file TEXT NOT NULL,"
        " source_table TEXT NOT NULL,"
        " layout_key TEXT NOT NULL,"
        " header_row INTEGER NOT NULL,"
        " headers_json TEXT NOT NULL,"
        " suggested_mapping_json TEXT NOT NULL,"
        " confidence_json TEXT NOT NULL,"
        " sample_rows_json TEXT NOT NULL,"
        " status TEXT NOT NULL,"
        " reason TEXT NOT NULL)"
    )


def _v4_reporting(conn: Connection) -> None:
    conn.exec_driver_sql(
        "CREATE TABLE report_templates ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " name TEXT NOT NULL UNIQUE,"
        " title TEXT NOT NULL,"
        " branding_text TEXT NOT NULL,"
        " sheets_json TEXT NOT NULL,"
        " kpi_filter_json TEXT NOT NULL,"
        " include_bom INTEGER NOT NULL DEFAULT 1,"
        " is_default INTEGER NOT NULL DEFAULT 0,"
        " updated_at TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE report_history ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " template_id INTEGER,"
        " template_name TEXT NOT NULL,"
        " format TEXT NOT NULL,"
        " title TEXT NOT NULL,"
        " output_path TEXT NOT NULL,"
        " sha256 TEXT NOT NULL,"
        " size_bytes INTEGER NOT NULL,"
        " record_count INTEGER NOT NULL,"
        " inputs_json TEXT NOT NULL,"
        " created_at TEXT NOT NULL)"
    )


def _v5_watched_folders(conn: Connection) -> None:
    conn.exec_driver_sql(
        "CREATE TABLE watched_folders ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " path TEXT NOT NULL UNIQUE,"
        " label TEXT NOT NULL,"
        " recursive INTEGER NOT NULL DEFAULT 1,"
        " enabled INTEGER NOT NULL DEFAULT 1,"
        " include_extensions_json TEXT NOT NULL DEFAULT '[]',"
        " include_patterns_json TEXT NOT NULL DEFAULT '[]',"
        " exclude_patterns_json TEXT NOT NULL DEFAULT '[]',"
        " copy_to_storage INTEGER NOT NULL DEFAULT 0,"
        " status TEXT NOT NULL DEFAULT 'active',"
        " last_error TEXT,"
        " last_scanned_at TEXT,"
        " created_at TEXT NOT NULL,"
        " updated_at TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE watched_files ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " folder_id INTEGER NOT NULL,"
        " path TEXT NOT NULL,"
        " stored_path TEXT,"
        " display_name TEXT NOT NULL,"
        " size_bytes INTEGER NOT NULL DEFAULT 0,"
        " mtime_ns INTEGER NOT NULL DEFAULT 0,"
        " sha256 TEXT,"
        " previous_sha256 TEXT,"
        " status TEXT NOT NULL,"
        " ignored INTEGER NOT NULL DEFAULT 0,"
        " import_id INTEGER,"
        " error_code TEXT,"
        " error_message TEXT,"
        " first_seen_at TEXT NOT NULL,"
        " last_seen_at TEXT NOT NULL,"
        " processed_at TEXT,"
        " UNIQUE(folder_id, path))"
    )
    conn.exec_driver_sql("CREATE INDEX ix_watched_files_folder ON watched_files(folder_id)")
    conn.exec_driver_sql("CREATE INDEX ix_watched_files_sha ON watched_files(sha256)")


def _v6_gmail_connector(conn: Connection) -> None:
    conn.exec_driver_sql(
        "CREATE TABLE gmail_downloads ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " message_id TEXT NOT NULL,"
        " thread_id TEXT,"
        " attachment_id TEXT NOT NULL,"
        " sender TEXT,"
        " subject TEXT,"
        " received_at TEXT,"
        " filename TEXT NOT NULL,"
        " mime_type TEXT,"
        " size_bytes INTEGER NOT NULL DEFAULT 0,"
        " sha256 TEXT,"
        " local_path TEXT,"
        " import_id INTEGER,"
        " status TEXT NOT NULL,"
        " error_code TEXT,"
        " error_message TEXT,"
        " created_at TEXT NOT NULL,"
        " updated_at TEXT NOT NULL,"
        " UNIQUE(message_id, attachment_id))"
    )
    conn.exec_driver_sql("CREATE INDEX ix_gmail_downloads_sha ON gmail_downloads(sha256)")
    conn.exec_driver_sql("CREATE INDEX ix_gmail_downloads_msg ON gmail_downloads(message_id)")


def _v7_automation(conn: Connection) -> None:
    conn.exec_driver_sql(
        "CREATE TABLE automation_recipes ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " name TEXT NOT NULL,"
        " version INTEGER NOT NULL DEFAULT 1,"
        " enabled INTEGER NOT NULL DEFAULT 1,"
        " paused_reason TEXT,"
        " sources_json TEXT NOT NULL,"
        " processing_json TEXT NOT NULL,"
        " outputs_json TEXT NOT NULL,"
        " exports_json TEXT NOT NULL,"
        " triggers_json TEXT NOT NULL,"
        " notifications_json TEXT NOT NULL,"
        " last_run_at TEXT,"
        " last_success_at TEXT,"
        " created_at TEXT NOT NULL,"
        " updated_at TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE automation_recipe_versions ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " recipe_id INTEGER NOT NULL,"
        " version INTEGER NOT NULL,"
        " snapshot_json TEXT NOT NULL,"
        " created_at TEXT NOT NULL,"
        " UNIQUE(recipe_id, version))"
    )
    conn.exec_driver_sql(
        "CREATE TABLE automation_runs ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " recipe_id INTEGER NOT NULL,"
        " recipe_name TEXT NOT NULL,"
        " recipe_version INTEGER NOT NULL,"
        " trigger_type TEXT NOT NULL,"
        " dry_run INTEGER NOT NULL DEFAULT 0,"
        " status TEXT NOT NULL,"
        " current_stage TEXT NOT NULL,"
        " stages_json TEXT NOT NULL,"
        " file_outcomes_json TEXT NOT NULL,"
        " outputs_json TEXT NOT NULL,"
        " export_results_json TEXT NOT NULL,"
        " logs_json TEXT NOT NULL,"
        " files_seen INTEGER NOT NULL DEFAULT 0,"
        " files_processed INTEGER NOT NULL DEFAULT 0,"
        " files_quarantined INTEGER NOT NULL DEFAULT 0,"
        " files_failed INTEGER NOT NULL DEFAULT 0,"
        " records_computed INTEGER NOT NULL DEFAULT 0,"
        " error_message TEXT,"
        " started_at TEXT NOT NULL,"
        " finished_at TEXT,"
        " duration_ms INTEGER NOT NULL DEFAULT 0)"
    )
    conn.exec_driver_sql("CREATE INDEX ix_automation_runs_recipe ON automation_runs(recipe_id)")
    conn.exec_driver_sql(
        "CREATE TABLE automation_run_items ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " run_id INTEGER NOT NULL,"
        " recipe_id INTEGER NOT NULL,"
        " recipe_version INTEGER NOT NULL,"
        " item_key TEXT NOT NULL,"
        " source_kind TEXT NOT NULL,"
        " source_ref TEXT NOT NULL,"
        " sha256 TEXT,"
        " import_id INTEGER,"
        " status TEXT NOT NULL,"
        " created_at TEXT NOT NULL,"
        " UNIQUE(recipe_id, recipe_version, item_key))"
    )
    conn.exec_driver_sql(
        "CREATE TABLE automation_exceptions ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " recipe_id INTEGER,"
        " run_id INTEGER,"
        " kind TEXT NOT NULL,"
        " severity TEXT NOT NULL,"
        " status TEXT NOT NULL DEFAULT 'open',"
        " source_file TEXT,"
        " layout_key TEXT,"
        " import_id INTEGER,"
        " review_id INTEGER,"
        " title TEXT NOT NULL,"
        " reason TEXT NOT NULL,"
        " action_hint TEXT NOT NULL DEFAULT 'none',"
        " created_at TEXT NOT NULL,"
        " resolved_at TEXT)"
    )
    conn.exec_driver_sql("CREATE INDEX ix_automation_exceptions_status ON automation_exceptions(status)")
    conn.exec_driver_sql(
        "CREATE TABLE notifications ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " kind TEXT NOT NULL,"
        " severity TEXT NOT NULL,"
        " title TEXT NOT NULL,"
        " message TEXT NOT NULL,"
        " action_route TEXT,"
        " recipe_id INTEGER,"
        " run_id INTEGER,"
        " read INTEGER NOT NULL DEFAULT 0,"
        " created_at TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE worker_heartbeat ("
        " worker_id TEXT PRIMARY KEY,"
        " pid INTEGER NOT NULL,"
        " status TEXT NOT NULL,"
        " started_at TEXT NOT NULL,"
        " last_heartbeat_at TEXT NOT NULL,"
        " active_jobs INTEGER NOT NULL DEFAULT 0,"
        " scheduled_jobs_json TEXT NOT NULL DEFAULT '[]',"
        " disk_free_mb INTEGER NOT NULL DEFAULT 0,"
        " os_service_installed INTEGER NOT NULL DEFAULT 0)"
    )


def _v8_export_destinations(conn: Connection) -> None:
    conn.exec_driver_sql(
        "CREATE TABLE export_profiles ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " name TEXT NOT NULL UNIQUE,"
        " destination_id TEXT NOT NULL,"
        " config_json TEXT NOT NULL,"
        " tables_json TEXT NOT NULL,"
        " excluded_fields_json TEXT NOT NULL DEFAULT '[]',"
        " anonymize_mode TEXT NOT NULL DEFAULT 'none',"
        " auto_approve INTEGER NOT NULL DEFAULT 0,"
        " approval_expiry_hours INTEGER NOT NULL DEFAULT 72,"
        " last_remote_id TEXT,"
        " last_remote_url TEXT,"
        " last_exported_at TEXT,"
        " created_at TEXT NOT NULL,"
        " updated_at TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE export_approvals ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " profile_id INTEGER,"
        " profile_name TEXT NOT NULL,"
        " destination_id TEXT NOT NULL,"
        " run_id INTEGER,"
        " status TEXT NOT NULL,"
        " payload_hash TEXT NOT NULL,"
        " preview_json TEXT NOT NULL,"
        " config_json TEXT NOT NULL,"
        " tables_json TEXT NOT NULL,"
        " excluded_fields_json TEXT NOT NULL,"
        " anonymize_mode TEXT NOT NULL,"
        " remote_id TEXT,"
        " remote_url TEXT,"
        " looker_url TEXT,"
        " error_message TEXT,"
        " created_at TEXT NOT NULL,"
        " expires_at TEXT NOT NULL,"
        " decided_at TEXT)"
    )
    conn.exec_driver_sql("CREATE INDEX ix_export_approvals_status ON export_approvals(status)")
    conn.exec_driver_sql(
        "CREATE TABLE export_audit_log ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " ts TEXT NOT NULL,"
        " action TEXT NOT NULL,"
        " destination_id TEXT NOT NULL,"
        " profile_id INTEGER,"
        " profile_name TEXT NOT NULL,"
        " fields_json TEXT NOT NULL,"
        " row_count INTEGER NOT NULL DEFAULT 0,"
        " payload_hash TEXT,"
        " status TEXT NOT NULL,"
        " remote_id TEXT,"
        " remote_url TEXT,"
        " error_message TEXT)"
    )


def _v9_v1_1_watched_folder_cutoff(conn: Connection) -> None:
    """v1.1: optional timestamp cutoff on watched_folders so users can watch new files only."""
    cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(watched_folders)").fetchall()}
    if "ignore_existing_before" not in cols:
        conn.exec_driver_sql("ALTER TABLE watched_folders ADD COLUMN ignore_existing_before TEXT")


MIGRATIONS: list[Callable[[Connection], None]] = [
    _v1_initial,
    _v2_imported_files,
    _v3_kpi_engine,
    _v4_reporting,
    _v5_watched_folders,
    _v6_gmail_connector,
    _v7_automation,
    _v8_export_destinations,
    _v9_v1_1_watched_folder_cutoff,
]
LATEST_VERSION = len(MIGRATIONS)


def current_version(conn: Connection) -> int:
    return int(conn.exec_driver_sql("PRAGMA user_version").scalar_one())


def migrate(engine: Engine) -> int:
    """Apply pending migrations. Returns the resulting schema version."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            version = current_version(conn)
            for target, step in enumerate(MIGRATIONS, start=1):
                if target > version:
                    log.info("Applying migration %s", target)
                    step(conn)
                    conn.exec_driver_sql(f"PRAGMA user_version = {target}")
                    version = target
            conn.exec_driver_sql("COMMIT")
        except Exception:
            conn.exec_driver_sql("ROLLBACK")
            raise
    return version
