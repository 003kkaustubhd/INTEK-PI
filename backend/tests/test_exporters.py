"""M8A Export Destinations tests (100% mocked Google APIs; zero real network or credentials).

Tests:
- Dropdown lists destinations grouped Local / Cloud
- Nothing cloud-bound exports without explicit approval
- Nothing cloud-bound exports in Offline mode
- Excluded and anonymized/pseudonymized fields are absent from payload
- Pending approval queue: only newest per profile kept, expires cleanly, publishes only on approve
- Scheduled M7 run parks Looker Studio export as Awaiting approval; idempotent refresh never duplicates rows
- Local CSV/XLSX and Local SQLite (tables + views) open and query cleanly
- Audit log records exports without storing row data; unpublish & disconnect work
- Pluggability: adding a stub destination class makes it appear in the dropdown automatically
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import openpyxl

from app.database.models import ExportApproval
from app.exporters.base import (
    DestinationMeta,
    DestinationStatus,
    ExportDestination,
    ExportPreview,
    ExportResult,
    build_preview_from_tables,
    prepare_export_tables,
)
from app.exporters.bigquery import BigQueryDestination
from app.exporters.google_sheets import GoogleSheetsDestination
from app.exporters.looker_studio import LookerStudioDestination
from tests.conftest import AUTH
from tests.test_gmail import SAMPLE_CLIENT_CONFIG, _valid_creds

SAMPLES = Path(__file__).resolve().parents[2] / "resources" / "sample_data"


class _FakeReq:
    def __init__(self, fn):
        self._fn = fn

    def execute(self):
        return self._fn()


class _FakeSheetsApi:
    def __init__(self) -> None:
        self.created_count = 0
        self.updates: list[dict] = []
        self.clears: list[str] = []
        self.sheets: dict[str, dict[str, list]] = {}

    def spreadsheets(self):
        api = self

        class _Values:
            def clear(self, spreadsheetId, range, body):
                def _run():
                    api.clears.append(f"{spreadsheetId}:{range}")
                    return {}
                return _FakeReq(_run)

            def update(self, spreadsheetId, range, valueInputOption, body):
                def _run():
                    tab = range.split("!")[0].strip("'")
                    api.sheets.setdefault(spreadsheetId, {})[tab] = body["values"]
                    api.updates.append({"id": spreadsheetId, "tab": tab, "rows": len(body["values"])})
                    return {"updatedRows": len(body["values"])}
                return _FakeReq(_run)

        class _Spreadsheets:
            def create(self, body):
                def _run():
                    api.created_count += 1
                    sid = f"sheet_{api.created_count}"
                    tabs = [s["properties"]["title"] for s in body.get("sheets", [])]
                    api.sheets[sid] = {t: [] for t in tabs}
                    return {
                        "spreadsheetId": sid,
                        "sheets": [{"properties": {"title": t, "sheetId": i}} for i, t in enumerate(tabs)],
                    }
                return _FakeReq(_run)

            def get(self, spreadsheetId):
                def _run():
                    tabs = list(api.sheets.get(spreadsheetId, {}).keys())
                    return {"sheets": [{"properties": {"title": t, "sheetId": i}} for i, t in enumerate(tabs)]}
                return _FakeReq(_run)

            def batchUpdate(self, spreadsheetId, body):
                return _FakeReq(lambda: {})

            def values(self):
                return _Values()

        return _Spreadsheets()


class _FakeDriveApi:
    def __init__(self) -> None:
        self.deleted_ids: list[str] = []

    def files(self):
        api = self

        class _Files:
            def delete(self, fileId):
                return _FakeReq(lambda: api.deleted_ids.append(fileId) or {})

        return _Files()


def _seed_processed_kpi_data(client) -> None:
    assert client.post("/api/v1/imports", json={"path": str(SAMPLES / "kpi_q1_emp_id.csv")}, headers=AUTH).status_code == 200
    client.post("/api/v1/processing/run", headers=AUTH)
    rev = client.get("/api/v1/processing/reviews", headers=AUTH).json()["reviews"][0]
    client.post(f"/api/v1/processing/reviews/{rev['id']}/approve", json={"mapping": rev["suggested_mapping"]}, headers=AUTH)


def _wire_mock_google_exports(client) -> tuple[_FakeSheetsApi, _FakeDriveApi, list[str]]:
    fake_sheets = _FakeSheetsApi()
    fake_drive = _FakeDriveApi()
    revoked: list[str] = []

    store = client.app.state.export_google_store
    sheets_dest = GoogleSheetsDestination(store, sheets_builder=lambda _c: fake_sheets, drive_builder=lambda _c: fake_drive)
    bq_dest = BigQueryDestination(store)
    looker_dest = LookerStudioDestination(sheets_dest, bq_dest)
    client.app.state.export_registry.register(sheets_dest)
    client.app.state.export_registry.register(bq_dest)
    client.app.state.export_registry.register(looker_dest)

    client.app.state.export_google_oauth_runner = lambda _cfg, offline_mode=False: _valid_creds()
    client.app.state.export_google_token_revoker = lambda tok, offline_mode=False: revoked.append(tok) or True

    client.post("/api/v1/exports/google/client-config", json={"client_config_json": json.dumps(SAMPLE_CLIENT_CONFIG)}, headers=AUTH)
    client.post("/api/v1/exports/google/connect", headers=AUTH)
    return fake_sheets, fake_drive, revoked


def test_local_files_and_local_sqlite_exports_and_privacy_controls(client, tmp_path: Path) -> None:
    # Auth required
    assert client.get("/api/v1/exports/destinations").status_code == 401
    _seed_processed_kpi_data(client)

    # Dropdown lists local + cloud destinations
    dests = client.get("/api/v1/exports/destinations", headers=AUTH).json()
    groups = [d["group"] for d in dests]
    assert "local" in groups and "cloud" in groups
    assert {d["id"] for d in dests} >= {"local_files", "local_sqlite", "looker_studio", "google_sheets", "bigquery"}

    # 1. Privacy controls: excluded_fields + anonymize + pseudonymize
    p_anon = client.post(
        "/api/v1/exports/preview",
        json={
            "destination_id": "local_files",
            "tables": ["employee_summary"],
            "excluded_fields": ["Department"],
            "anonymize_mode": "anonymize",
        },
        headers=AUTH,
    ).json()
    cols = p_anon["tables"][0]["columns"]
    assert "Department" not in cols
    assert "Employee ID" not in cols and "Employee Name" not in cols and "Employee Key" not in cols

    p_pseudo = client.post(
        "/api/v1/exports/preview",
        json={"destination_id": "local_files", "tables": ["employee_summary"], "anonymize_mode": "pseudonymize"},
        headers=AUTH,
    ).json()
    sample_names = [row[2] for row in p_pseudo["tables"][0]["sample_rows"]]
    assert all(str(n).startswith("EMP-") for n in sample_names)
    assert "Asha Testperson" not in json.dumps(p_pseudo)

    # 2. Local BI Files export (CSV + XLSX) opens cleanly with openpyxl
    bi_dir = tmp_path / "bi_drop"
    ex_files = client.post(
        "/api/v1/exports/execute",
        json={"destination_id": "local_files", "config": {"folder_path": str(bi_dir)}},
        headers=AUTH,
    )
    assert ex_files.status_code == 200
    assert (bi_dir / "kpi_department_summary.csv").is_file()
    wb = openpyxl.load_workbook(bi_dir / "kpi_bi_dataset.xlsx")
    assert "department_summary" in wb.sheetnames
    wb.close()

    # 3. Local SQLite DB export opens cleanly with sqlite3 and includes analytical views
    db_file = tmp_path / "kpi_bi.sqlite"
    ex_db = client.post(
        "/api/v1/exports/execute",
        json={"destination_id": "local_sqlite", "config": {"db_path": str(db_file)}},
        headers=AUTH,
    )
    assert ex_db.status_code == 200 and db_file.is_file()
    conn = sqlite3.connect(str(db_file))
    try:
        jmode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert jmode.lower() == "delete"
        dept_rows = conn.execute("SELECT * FROM v_department_kpis").fetchall()
        assert len(dept_rows) >= 2
    finally:
        conn.close()


def test_cloud_approval_offline_block_scheduled_queue_idempotent_refresh_unpublish_and_disconnect(client) -> None:
    _seed_processed_kpi_data(client)
    fake_sheets, fake_drive, revoked = _wire_mock_google_exports(client)

    # 1. Nothing cloud-bound exports without explicit approval
    no_app = client.post(
        "/api/v1/exports/execute",
        json={"destination_id": "looker_studio", "config": {"spreadsheet_title": "Unapproved"}, "approved": False},
        headers=AUTH,
    )
    assert no_app.status_code == 400
    assert fake_sheets.created_count == 0

    # 2. Nothing cloud-bound exports while Offline mode is ON
    client.put("/api/v1/settings", json={"offline_mode": True}, headers=AUTH)
    off_dests = client.get("/api/v1/exports/destinations", headers=AUTH).json()
    looker_meta = next(d for d in off_dests if d["id"] == "looker_studio")
    assert looker_meta["status"]["available"] is False
    assert "Offline mode" in (looker_meta["status"]["reason"] or "")
    assert (
        client.post(
            "/api/v1/exports/execute",
            json={"destination_id": "looker_studio", "config": {"spreadsheet_title": "Off"}, "approved": True},
            headers=AUTH,
        ).status_code
        == 403
    )
    client.put("/api/v1/settings", json={"offline_mode": False}, headers=AUTH)

    # 3. Create Looker Studio profile (auto_approve defaults to False) & attach to M7 recipe
    prof = client.post(
        "/api/v1/exports/profiles",
        json={
            "name": "Exec Looker Studio",
            "destination_id": "looker_studio",
            "config": {"spreadsheet_title": "INTEK-PI Live KPI", "backend": "sheets"},
            "anonymize_mode": "pseudonymize",
        },
        headers=AUTH,
    ).json()
    assert prof["auto_approve"] is False
    pid = prof["id"]

    rec = client.post(
        "/api/v1/automation/recipes",
        json={"name": "Nightly Looker", "sources": {}, "exports": {"profile_ids": [pid]}},
        headers=AUTH,
    ).json()

    # Scheduled run #1 parks export in Awaiting approval — ZERO cloud writes!
    r1 = client.post(f"/api/v1/automation/recipes/{rec['id']}/run", json={"dry_run": False}, headers=AUTH).json()
    assert r1["export_results"][0]["status"] == "awaiting_approval"
    assert fake_sheets.created_count == 0

    # Scheduled run #2 supersedes run #1's pending approval (only newest per profile kept!)
    r2 = client.post(f"/api/v1/automation/recipes/{rec['id']}/run", json={"dry_run": False}, headers=AUTH).json()
    assert r2["export_results"][0]["status"] == "awaiting_approval"
    pending = client.get("/api/v1/exports/approvals?status=awaiting_approval", headers=AUTH).json()
    assert len(pending) == 1
    approval_id = pending[0]["id"]

    # Approve -> publishes to Google Sheets & returns verified Looker Studio Linking API URL
    pub = client.post(f"/api/v1/exports/approvals/{approval_id}/approve", headers=AUTH)
    assert pub.status_code == 200
    pb = pub.json()
    assert pb["status"] == "published"
    assert fake_sheets.created_count == 1
    assert "lookerstudio.google.com/reporting/create" in pb["looker_url"]
    assert "ds.%2A.connector=googleSheets" in pb["looker_url"]

    # Run #3 + Approve -> updates SAME sheet in-place (created_count still 1, cleared before write -> no duplicate rows!)
    client.post(f"/api/v1/automation/recipes/{rec['id']}/run", json={"dry_run": False}, headers=AUTH)
    pending2 = client.get("/api/v1/exports/approvals?status=awaiting_approval", headers=AUTH).json()
    pub2 = client.post(f"/api/v1/exports/approvals/{pending2[0]['id']}/approve", headers=AUTH).json()
    assert pub2["status"] == "published"
    assert fake_sheets.created_count == 1  # updated in-place, not recreated!
    assert len(fake_sheets.clears) >= 6  # cleared before each write!

    # Expired approval cannot be published
    client.post(f"/api/v1/automation/recipes/{rec['id']}/run", json={"dry_run": False}, headers=AUTH)
    pending3 = client.get("/api/v1/exports/approvals?status=awaiting_approval", headers=AUTH).json()
    with client.app.state.session_factory.begin() as s:
        row = s.get(ExportApproval, pending3[0]["id"])
        row.expires_at = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    assert client.post(f"/api/v1/exports/approvals/{pending3[0]['id']}/approve", headers=AUTH).status_code == 409

    # Audit log recorded without leaking employee names
    audit = client.get("/api/v1/exports/audit", headers=AUTH).json()
    assert len(audit) >= 2
    assert "Asha Testperson" not in json.dumps(audit)

    # Unpublish deletes app-created Sheet via Drive API; Disconnect revokes & clears credentials
    unpub = client.post(f"/api/v1/exports/profiles/{pid}/unpublish", headers=AUTH)
    assert unpub.status_code == 200 and fake_drive.deleted_ids == ["sheet_1"]

    disc = client.post("/api/v1/exports/google/disconnect", headers=AUTH)
    assert disc.status_code == 200 and disc.json()["connected"] is False
    assert revoked == ["fake-refresh-token"]


def test_pluggable_third_destination_appears_in_dropdown(client) -> None:
    class StubPowerBiDestination(ExportDestination):
        meta = DestinationMeta(
            id="stub_powerbi",
            name="Power BI Service (Stub)",
            description="Example pluggable destination added with one class.",
            group="cloud",
            requires_internet=True,
            requires_approval=True,
            auth_type="none",
        )

        def validate_config(self, config):
            return []

        def status(self, *, offline_mode):
            return DestinationStatus(available=not offline_mode, connected=True)

        def test_connection(self, config, *, offline_mode):
            return True, "OK"

        def preview(self, dataset, config, *, table_names=None, excluded_fields=None, anonymize_mode="none"):
            tables, digest = prepare_export_tables(dataset, table_names=table_names, excluded_fields=excluded_fields, anonymize_mode=anonymize_mode)
            return build_preview_from_tables(
                self.meta, tables, digest, target_summary="Power BI", remote_storage_note="Stub",
                excluded_fields=excluded_fields or [], anonymize_mode=anonymize_mode,
            )

        def export(self, dataset, config, *, data_dir, offline_mode, **kwargs):
            return ExportResult(self.meta.id, "published")

    client.app.state.export_registry.register(StubPowerBiDestination())
    dests = client.get("/api/v1/exports/destinations", headers=AUTH).json()
    assert any(d["id"] == "stub_powerbi" and d["name"] == "Power BI Service (Stub)" for d in dests)
