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


MIGRATIONS: list[Callable[[Connection], None]] = [_v1_initial, _v2_imported_files, _v3_kpi_engine, _v4_reporting]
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
