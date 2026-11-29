"""Local SQLite Database destination for BI tools (M8A): portable SQLite with clean tables & SQL views."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from app.exporters.base import (
    ALL_EXPORT_TABLES,
    DestinationMeta,
    DestinationStatus,
    ExportDestination,
    ExportPreview,
    ExportResult,
    build_preview_from_tables,
    prepare_export_tables,
)
from app.reporting.data import ReportDataset

_COL_SAFE_RE = re.compile(r"[^a-z0-9_]+")


def _sql_ident(name: str) -> str:
    clean = _COL_SAFE_RE.sub("_", name.strip().lower()).strip("_")
    if not clean or clean[0].isdigit():
        clean = f"col_{clean}"
    return clean


class LocalSqliteDestination(ExportDestination):
    meta = DestinationMeta(
        id="local_sqlite",
        name="Local Database for BI tools (SQLite)",
        description="Creates a portable SQLite database with clean tables and analytical views for Metabase, Superset, Grafana, or Power BI Desktop.",
        group="local",
        requires_internet=False,
        requires_approval=False,
        auth_type="none",
        supports_delete=False,
        supports_live_refresh=True,
    )

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        db_path = str(config.get("db_path") or "").strip()
        if db_path and not Path(db_path).is_absolute():
            errs.append("Database path must be an absolute path (or leave blank for default app-data/bi_exports/kpi_bi.sqlite).")
        return errs

    def status(self, *, offline_mode: bool) -> DestinationStatus:
        return DestinationStatus(available=True, connected=True, reason=None)

    def test_connection(self, config: dict[str, Any], *, offline_mode: bool) -> tuple[bool, str]:
        errs = self.validate_config(config)
        if errs:
            return False, errs[0]
        return True, "Local SQLite BI export is ready (no internet required)."

    def preview(
        self,
        dataset: ReportDataset,
        config: dict[str, Any],
        *,
        table_names: list[str] | None = None,
        excluded_fields: list[str] | None = None,
        anonymize_mode: str = "none",
    ) -> ExportPreview:
        tables, digest = prepare_export_tables(
            dataset,
            table_names=table_names or list(ALL_EXPORT_TABLES),
            excluded_fields=excluded_fields,
            anonymize_mode=anonymize_mode,
        )
        db_path = str(config.get("db_path") or "(default app-data/bi_exports/kpi_bi.sqlite)").strip()
        return build_preview_from_tables(
            self.meta,
            tables,
            digest,
            target_summary=f"Local SQLite file: {db_path}",
            remote_storage_note="Local only — portable SQLite file (WAL off for BI compatibility). Nothing leaves your PC.",
            excluded_fields=excluded_fields or [],
            anonymize_mode=anonymize_mode,
        )

    def export(
        self,
        dataset: ReportDataset,
        config: dict[str, Any],
        *,
        data_dir: Path,
        offline_mode: bool,
        table_names: list[str] | None = None,
        excluded_fields: list[str] | None = None,
        anonymize_mode: str = "none",
        existing_remote_id: str | None = None,
    ) -> ExportResult:
        tables, digest = prepare_export_tables(
            dataset,
            table_names=table_names or list(ALL_EXPORT_TABLES),
            excluded_fields=excluded_fields,
            anonymize_mode=anonymize_mode,
        )
        raw_path = str(config.get("db_path") or "").strip()
        db_path = Path(raw_path) if raw_path else (data_dir / "bi_exports" / "kpi_bi.sqlite")
        db_path.parent.mkdir(parents=True, exist_ok=True)

        # Atomic write to temp file then replace, with journal_mode=DELETE (portable for BI tools)
        tmp_path = db_path.with_suffix(".sqlite.tmp")
        tmp_path.unlink(missing_ok=True)
        total_rows = 0
        created_tables: set[str] = set()

        conn = sqlite3.connect(str(tmp_path))
        try:
            conn.execute("PRAGMA journal_mode = DELETE")
            for t in tables:
                tname = _sql_ident(t.name)
                created_tables.add(tname)
                col_defs: list[str] = []
                col_names: list[str] = []
                for idx, c in enumerate(t.columns):
                    cname = _sql_ident(c)
                    if cname in col_names:
                        cname = f"{cname}_{idx}"
                    col_names.append(cname)
                    # Infer SQLite affinity from sample values
                    sample_val = next((r[idx] for r in t.rows if idx < len(r) and r[idx] is not None), None)
                    sql_type = "REAL" if isinstance(sample_val, float) else ("INTEGER" if isinstance(sample_val, int) else "TEXT")
                    col_defs.append(f'"{cname}" {sql_type}')
                conn.execute(f'CREATE TABLE "{tname}" ({", ".join(col_defs)})')
                if t.rows:
                    placeholders = ", ".join("?" for _ in col_names)
                    conn.executemany(f'INSERT INTO "{tname}" VALUES ({placeholders})', t.rows)
                    total_rows += len(t.rows)

            # Analytical views for BI tools
            if "department_summary" in created_tables:
                conn.execute(
                    "CREATE VIEW v_department_kpis AS "
                    "SELECT * FROM department_summary ORDER BY avg_achievement DESC"
                )
            if "monthly_trends" in created_tables:
                conn.execute("CREATE VIEW v_monthly_performance AS SELECT * FROM monthly_trends ORDER BY month ASC")
            if "employee_summary" in created_tables:
                conn.execute(
                    "CREATE VIEW v_top_employees AS "
                    "SELECT * FROM employee_summary ORDER BY avg_achievement DESC LIMIT 50"
                )
            conn.commit()
        finally:
            conn.close()

        tmp_path.replace(db_path)
        return ExportResult(
            destination_id=self.meta.id,
            status="exported",
            remote_id=str(db_path),
            remote_url=None,
            local_paths=[str(db_path)],
            row_count=total_rows,
            payload_hash=digest,
        )
