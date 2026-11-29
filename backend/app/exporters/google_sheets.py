"""Google Sheets cloud export destination (M8A).

Creates or idempotently updates a spreadsheet in the user's Google account (clears & replaces
sheet tabs so re-running never duplicates rows). Supports unpublish/delete for sheets created
by INTEK-PI via Drive's per-file `drive.file` scope. Enforces `check_egress`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from googleapiclient.discovery import build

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


class GoogleSheetsDestination(ExportDestination):
    meta = DestinationMeta(
        id="google_sheets",
        name="Google Sheets",
        description="Creates or updates a live Google Sheet in your Google account (idempotent replace, per-publish approval).",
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
        sheets_builder: Callable[[Any], Any] | None = None,
        drive_builder: Callable[[Any], Any] | None = None,
    ) -> None:
        self.store = store
        self._sheets_builder = sheets_builder or (lambda c: build("sheets", "v4", credentials=c, cache_discovery=False))
        self._drive_builder = drive_builder or (lambda c: build("drive", "v3", credentials=c, cache_discovery=False))

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        title = str(config.get("spreadsheet_title") or "").strip()
        sid = str(config.get("spreadsheet_id") or "").strip()
        if not title and not sid:
            errs.append("Provide a spreadsheet title (to create) or an existing spreadsheet_id (to update).")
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
        check_egress("sheets.googleapis.com", offline_mode=offline_mode)
        creds = self.store.load_credentials(offline_mode=offline_mode)
        self._sheets_builder(creds)
        return True, "Connected to Google Sheets API."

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
        title = str(config.get("spreadsheet_title") or "INTEK-PI KPI Dataset").strip()
        sid = str(config.get("spreadsheet_id") or "").strip()
        target = f"Google Sheet '{title}' (update {sid})" if sid else f"Google Sheet '{title}' (create in your Google Drive)"
        return build_preview_from_tables(
            self.meta,
            tables,
            digest,
            target_summary=target,
            remote_storage_note="Stored as a Google Sheet in your own Google account (sheets.googleapis.com). Requires explicit approval.",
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
        check_egress("sheets.googleapis.com", offline_mode=offline_mode)
        creds = self.store.load_credentials(offline_mode=offline_mode)
        sheets_svc = self._sheets_builder(creds)

        tables, digest = prepare_export_tables(
            dataset,
            table_names=table_names or list(DEFAULT_CLOUD_TABLES),
            excluded_fields=excluded_fields,
            anonymize_mode=anonymize_mode,
        )
        title = str(config.get("spreadsheet_title") or "INTEK-PI KPI Dataset").strip()
        spreadsheet_id = str(config.get("spreadsheet_id") or existing_remote_id or "").strip()
        first_sheet_gid = 0

        if not spreadsheet_id:
            body = {
                "properties": {"title": title},
                "sheets": [{"properties": {"title": t.name[:100]}} for t in tables],
            }
            created = sheets_svc.spreadsheets().create(body=body).execute()
            spreadsheet_id = str(created["spreadsheetId"])
            sheet_list = created.get("sheets") or []
            if sheet_list:
                first_sheet_gid = int((sheet_list[0].get("properties") or {}).get("sheetId", 0))
        else:
            meta = sheets_svc.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
            existing_tabs = {
                str((s.get("properties") or {}).get("title")): int((s.get("properties") or {}).get("sheetId", 0))
                for s in (meta.get("sheets") or [])
            }
            missing_reqs = [
                {"addSheet": {"properties": {"title": t.name[:100]}}}
                for t in tables
                if t.name[:100] not in existing_tabs
            ]
            if missing_reqs:
                sheets_svc.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": missing_reqs}).execute()
            if tables and tables[0].name[:100] in existing_tabs:
                first_sheet_gid = existing_tabs[tables[0].name[:100]]

        # Idempotent replace: clear each worksheet range then write headers + rows
        total_rows = 0
        for t in tables:
            tab = t.name[:100]
            sheets_svc.spreadsheets().values().clear(spreadsheetId=spreadsheet_id, range=f"'{tab}'!A:ZZ", body={}).execute()
            values = [t.columns] + [[("" if v is None else v) for v in row] for row in t.rows]
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=f"'{tab}'!A1",
                valueInputOption="RAW",
                body={"values": values},
            ).execute()
            total_rows += len(t.rows)

        sheet_url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit#gid={first_sheet_gid}"
        return ExportResult(
            destination_id=self.meta.id,
            status="published",
            remote_id=f"{spreadsheet_id}:{first_sheet_gid}",
            remote_url=sheet_url,
            row_count=total_rows,
            payload_hash=digest,
        )

    def delete_remote(self, remote_id: str, config: dict[str, Any], *, offline_mode: bool) -> tuple[bool, str]:
        check_egress("www.googleapis.com", offline_mode=offline_mode)
        creds = self.store.load_credentials(offline_mode=offline_mode)
        drive_svc = self._drive_builder(creds)
        file_id = remote_id.split(":")[0]
        drive_svc.files().delete(fileId=file_id).execute()
        return True, f"Deleted Google Sheet {file_id} from Google Drive."
