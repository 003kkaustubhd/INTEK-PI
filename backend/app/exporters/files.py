"""Local BI Files destination (M8A): writes stable CSV & Excel files into a BI drop folder (no internet)."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from openpyxl import Workbook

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


class LocalFilesDestination(ExportDestination):
    meta = DestinationMeta(
        id="local_files",
        name="Files for BI tools (CSV & Excel)",
        description="Writes stable CSV and Excel files to a local BI drop folder for Power BI Desktop, Tableau Desktop, or Excel.",
        group="local",
        requires_internet=False,
        requires_approval=False,
        auth_type="none",
        supports_delete=False,
        supports_live_refresh=True,
    )

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        folder = str(config.get("folder_path") or "").strip()
        if folder and not Path(folder).is_absolute():
            errs.append("BI drop folder path must be an absolute path (or leave blank for default app-data folder).")
        return errs

    def status(self, *, offline_mode: bool) -> DestinationStatus:
        return DestinationStatus(available=True, connected=True, reason=None)

    def test_connection(self, config: dict[str, Any], *, offline_mode: bool) -> tuple[bool, str]:
        errs = self.validate_config(config)
        if errs:
            return False, errs[0]
        folder = str(config.get("folder_path") or "").strip()
        if folder:
            p = Path(folder)
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                return False, f"Cannot write to folder: {exc}"
        return True, "Local BI drop folder is ready (no internet required)."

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
        folder = str(config.get("folder_path") or "(default app-data/bi_exports/files)").strip()
        return build_preview_from_tables(
            self.meta,
            tables,
            digest,
            target_summary=f"Local folder: {folder}",
            remote_storage_note="Local only — nothing leaves your PC.",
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
        raw_folder = str(config.get("folder_path") or "").strip()
        out_dir = Path(raw_folder) if raw_folder else (data_dir / "bi_exports" / "files")
        out_dir.mkdir(parents=True, exist_ok=True)

        written: list[str] = []
        total_rows = 0
        include_bom = bool(config.get("utf8_bom", True))
        enc = "utf-8-sig" if include_bom else "utf-8"

        # 1. Stable per-table CSV files (idempotent overwrite — BI tools refresh without relinking)
        for t in tables:
            csv_path = out_dir / f"kpi_{t.name}.csv"
            with csv_path.open("w", encoding=enc, newline="") as fh:
                w = csv.writer(fh)
                w.writerow(t.columns)
                w.writerows(t.rows)
            written.append(str(csv_path))
            total_rows += len(t.rows)

        # 2. Combined stable Excel workbook for BI tools
        if config.get("include_xlsx", True):
            wb = Workbook()
            if wb.active is not None:
                wb.remove(wb.active)
            for t in tables:
                ws = wb.create_sheet(title=t.name[:31])
                ws.append(t.columns)
                for row in t.rows:
                    ws.append(row)
            xlsx_path = out_dir / "kpi_bi_dataset.xlsx"
            wb.save(str(xlsx_path))
            written.append(str(xlsx_path))

        return ExportResult(
            destination_id=self.meta.id,
            status="exported",
            remote_id=str(out_dir),
            remote_url=None,
            local_paths=written,
            row_count=total_rows,
            payload_hash=digest,
        )
