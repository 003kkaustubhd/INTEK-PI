"""Looker Studio destination (M8A): publishes via Google Sheets or BigQuery and builds the
verified Looker Studio Linking API URL (https://developers.google.com/looker-studio/integrate/linking-api).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from app.exporters.base import (
    DEFAULT_CLOUD_TABLES,
    DestinationMeta,
    DestinationStatus,
    ExportDestination,
    ExportPreview,
    ExportResult,
)
from app.exporters.bigquery import BigQueryDestination
from app.exporters.google_sheets import GoogleSheetsDestination
from app.reporting.data import ReportDataset


def build_looker_studio_linking_url(
    *,
    backend: str,
    remote_id: str,
    report_name: str = "INTEK-PI KPI Report",
    template_report_id: str | None = None,
) -> str:
    """Build a verified Looker Studio Linking API URL carrying ONLY resource IDs (never data).

    Uses the wildcard alias `ds.*` when no custom template report ID is supplied (Looker Studio's
    default blank report rejects `ds0` with "ds0 is not a valid data source alias for this report").
    """
    params: dict[str, str] = {"r.reportName": report_name}
    if template_report_id and template_report_id.strip():
        params["c.reportId"] = template_report_id.strip()
        alias = "ds0"
    else:
        alias = "*"

    if backend == "bigquery":
        parts = remote_id.split(".")
        if len(parts) == 3:
            params[f"ds.{alias}.connector"] = "bigQuery"
            params[f"ds.{alias}.type"] = "TABLE"
            params[f"ds.{alias}.projectId"] = parts[0]
            params[f"ds.{alias}.datasetId"] = parts[1]
            params[f"ds.{alias}.tableId"] = parts[2]
    else:
        parts = remote_id.split(":")
        sid = parts[0]
        gid = parts[1] if len(parts) > 1 else "0"
        params[f"ds.{alias}.connector"] = "googleSheets"
        params[f"ds.{alias}.spreadsheetId"] = sid
        params[f"ds.{alias}.worksheetId"] = gid
        params[f"ds.{alias}.hasHeader"] = "true"

    return f"https://lookerstudio.google.com/reporting/create?{urlencode(params)}"


class LookerStudioDestination(ExportDestination):
    meta = DestinationMeta(
        id="looker_studio",
        name="Looker Studio (Live Dashboard)",
        description="Publishes KPI tables to Google Sheets or BigQuery and opens them in Looker Studio via the Linking API.",
        group="cloud",
        requires_internet=True,
        requires_approval=True,
        auth_type="google_oauth",
        supports_delete=True,
        supports_live_refresh=True,
    )

    def __init__(self, sheets: GoogleSheetsDestination, bigquery: BigQueryDestination) -> None:
        self._sheets = sheets
        self._bigquery = bigquery

    def _delegate(self, config: dict[str, Any]) -> ExportDestination:
        return self._bigquery if str(config.get("backend") or "sheets").lower() == "bigquery" else self._sheets

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        return self._delegate(config).validate_config(config)

    def status(self, *, offline_mode: bool) -> DestinationStatus:
        return self._sheets.status(offline_mode=offline_mode)

    def test_connection(self, config: dict[str, Any], *, offline_mode: bool) -> tuple[bool, str]:
        return self._delegate(config).test_connection(config, offline_mode=offline_mode)

    def preview(
        self,
        dataset: ReportDataset,
        config: dict[str, Any],
        *,
        table_names: list[str] | None = None,
        excluded_fields: list[str] | None = None,
        anonymize_mode: str = "none",
    ) -> ExportPreview:
        base_prev = self._delegate(config).preview(
            dataset,
            config,
            table_names=table_names or list(DEFAULT_CLOUD_TABLES),
            excluded_fields=excluded_fields,
            anonymize_mode=anonymize_mode,
        )
        backend = str(config.get("backend") or "sheets").lower()
        return ExportPreview(
            destination_id=self.meta.id,
            destination_name=self.meta.name,
            group=self.meta.group,
            requires_approval=True,
            target_summary=f"Looker Studio via {base_prev.target_summary}",
            remote_storage_note=(
                f"Publishes data to your own Google {'BigQuery dataset' if backend == 'bigquery' else 'Sheet'} "
                "so Looker Studio can refresh live. Opening the Looker Studio link sends resource IDs only, never data."
            ),
            tables=base_prev.tables,
            total_rows=base_prev.total_rows,
            fields_included=base_prev.fields_included,
            excluded_fields=base_prev.excluded_fields,
            anonymize_mode=base_prev.anonymize_mode,
            payload_hash=base_prev.payload_hash,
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
        backend = str(config.get("backend") or "sheets").lower()
        res = self._delegate(config).export(
            dataset,
            config,
            data_dir=data_dir,
            offline_mode=offline_mode,
            table_names=table_names or list(DEFAULT_CLOUD_TABLES),
            excluded_fields=excluded_fields,
            anonymize_mode=anonymize_mode,
            existing_remote_id=existing_remote_id,
        )
        if res.status != "published" or not res.remote_id:
            return res
        looker_url = build_looker_studio_linking_url(
            backend=backend,
            remote_id=res.remote_id,
            report_name=str(config.get("report_name") or config.get("spreadsheet_title") or "INTEK-PI KPI Report"),
            template_report_id=config.get("template_report_id") or os.environ.get("INTEK_LOOKER_TEMPLATE_ID"),
        )
        return ExportResult(
            destination_id=self.meta.id,
            status="published",
            remote_id=res.remote_id,
            remote_url=res.remote_url,
            looker_url=looker_url,
            row_count=res.row_count,
            payload_hash=res.payload_hash,
        )

    def delete_remote(self, remote_id: str, config: dict[str, Any], *, offline_mode: bool) -> tuple[bool, str]:
        return self._delegate(config).delete_remote(remote_id, config, offline_mode=offline_mode)
