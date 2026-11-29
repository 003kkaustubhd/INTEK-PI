"""BigQuery cloud export destination (M8A) via google-api-python-client REST v2.

Idempotently loads tables with WRITE_TRUNCATE into a user-chosen GCP project & dataset
(giving full data-residency control). Enforces `check_egress`.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any, Callable

from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload

from app.core.network import check_egress
from app.exporters.base import (
    DEFAULT_CLOUD_TABLES,
    DestinationMeta,
    DestinationStatus,
    ExportDestination,
    ExportPreview,
    ExportResult,
    build_preview_from_tables,
    prepare_export_tables,
)
from app.exporters.google_auth import GoogleExportCredentialStore
from app.reporting.data import ReportDataset


class BigQueryDestination(ExportDestination):
    meta = DestinationMeta(
        id="bigquery",
        name="Google BigQuery",
        description="Loads tables into your own Google Cloud BigQuery dataset (WRITE_TRUNCATE idempotent refresh, region control).",
        group="cloud",
        requires_internet=True,
        requires_approval=True,
        auth_type="google_oauth",
        supports_delete=True,
        supports_live_refresh=True,
    )

    def __init__(
        self,
        store: GoogleExportCredentialStore,
        *,
        bq_builder: Callable[[Any], Any] | None = None,
    ) -> None:
        self.store = store
        self._bq_builder = bq_builder or (lambda c: build("bigquery", "v2", credentials=c, cache_discovery=False))

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        if not str(config.get("project_id") or "").strip():
            errs.append("BigQuery project_id is required.")
        if not str(config.get("dataset_id") or "").strip():
            errs.append("BigQuery dataset_id is required.")
        return errs

    def status(self, *, offline_mode: bool) -> DestinationStatus:
        if offline_mode:
            return DestinationStatus(available=False, reason="Offline mode is ON: cloud exports are blocked.", connected=False)
        st = self.store.status_dict()
        if not st["has_client_config"]:
            return DestinationStatus(available=False, reason="Google OAuth client not configured in Integrations.", connected=False)
        if not st["connected"]:
            return DestinationStatus(available=False, reason="Google export account not connected.", connected=False)
        return DestinationStatus(available=True, connected=True, account_email=st.get("account_email"))

    def test_connection(self, config: dict[str, Any], *, offline_mode: bool) -> tuple[bool, str]:
        errs = self.validate_config(config)
        if errs:
            return False, errs[0]
        check_egress("bigquery.googleapis.com", offline_mode=offline_mode)
        creds = self.store.load_credentials(offline_mode=offline_mode)
        svc = self._bq_builder(creds)
        svc.datasets().get(projectId=config["project_id"], datasetId=config["dataset_id"]).execute()
        return True, f"Connected to BigQuery dataset {config['project_id']}.{config['dataset_id']}."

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
            table_names=table_names or list(DEFAULT_CLOUD_TABLES),
            excluded_fields=excluded_fields,
            anonymize_mode=anonymize_mode,
        )
        proj = str(config.get("project_id") or "<project_id>").strip()
        ds_id = str(config.get("dataset_id") or "<dataset_id>").strip()
        return build_preview_from_tables(
            self.meta,
            tables,
            digest,
            target_summary=f"BigQuery: {proj}.{ds_id} (WRITE_TRUNCATE)",
            remote_storage_note="Stored in your own Google Cloud BigQuery dataset (bigquery.googleapis.com). Requires explicit approval.",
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
        errs = self.validate_config(config)
        if errs:
            return ExportResult(self.meta.id, "failed", error_message=errs[0])
        check_egress("bigquery.googleapis.com", offline_mode=offline_mode)
        creds = self.store.load_credentials(offline_mode=offline_mode)
        svc = self._bq_builder(creds)

        proj = str(config["project_id"]).strip()
        ds_id = str(config["dataset_id"]).strip()
        prefix = str(config.get("table_prefix") or "kpi_").strip()

        tables, digest = prepare_export_tables(
            dataset,
            table_names=table_names or list(DEFAULT_CLOUD_TABLES),
            excluded_fields=excluded_fields,
            anonymize_mode=anonymize_mode,
        )
        total_rows = 0
        first_table_id = ""
        for t in tables:
            tid = f"{prefix}{t.name}"
            if not first_table_id:
                first_table_id = tid
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(t.columns)
            w.writerows(t.rows)
            media = MediaIoBaseUpload(io.BytesIO(buf.getvalue().encode("utf-8")), mimetype="text/csv")
            job_body = {
                "configuration": {
                    "load": {
                        "destinationTable": {"projectId": proj, "datasetId": ds_id, "tableId": tid},
                        "sourceFormat": "CSV",
                        "skipLeadingRows": 1,
                        "autodetect": True,
                        "writeDisposition": "WRITE_TRUNCATE",
                    }
                }
            }
            svc.jobs().insert(projectId=proj, body=job_body, media_body=media).execute()
            total_rows += len(t.rows)

        remote_id = f"{proj}.{ds_id}.{first_table_id}"
        bq_url = f"https://console.cloud.google.com/bigquery?project={proj}&d={ds_id}&t={first_table_id}&page=table"
        return ExportResult(
            destination_id=self.meta.id,
            status="published",
            remote_id=remote_id,
            remote_url=bq_url,
            row_count=total_rows,
            payload_hash=digest,
        )

    def delete_remote(self, remote_id: str, config: dict[str, Any], *, offline_mode: bool) -> tuple[bool, str]:
        check_egress("bigquery.googleapis.com", offline_mode=offline_mode)
        creds = self.store.load_credentials(offline_mode=offline_mode)
        svc = self._bq_builder(creds)
        parts = remote_id.split(".")
        if len(parts) != 3:
            return False, "Invalid BigQuery remote_id format."
        svc.tables().delete(projectId=parts[0], datasetId=parts[1], tableId=parts[2]).execute()
        return True, f"Deleted BigQuery table {remote_id}."
