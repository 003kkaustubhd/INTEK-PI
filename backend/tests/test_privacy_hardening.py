"""M8B tests: Offline mode lockdown, remote-URL bundle scan, retention/delete, no-retention mode, log scrubbing."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.logging import configure_logging
from app.database.models import (
    ActivityLog,
    AutomationRecipe,
    AutomationRun,
    AutomationRunItem,
    CleaningLogEntry,
    DataQualityIssueRow,
    ExportProfile,
    ImportedFile,
    KpiRecord,
    MappingProfile,
    ReportHistory,
    WatchedFolder,
)
from app.exporters.google_auth import GoogleExportCredentialStore
from app.exporters.registry import create_default_registry
from app.integrations.gmail.credentials import KeyringCredentialStore
from app.integrations.gmail.service import GmailService
from app.main import create_app
from app.scheduler.orchestrator import run_recipe
from app.security.permissions import restrict_directory_to_current_user
from .conftest import InMemorySecretBackend

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = REPO_ROOT / "resources" / "sample_data"
TOKEN = "m8b-secret-api-token-998877-pad-0000000000000000"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}

BANNED_REMOTE_DOMAINS = (
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "cdn.plot.ly",
    "unpkg.com",
    "cdnjs.cloudflare.com",
    "cdn.jsdelivr.net",
    "google-analytics.com",
    "googletagmanager.com",
    "sentry.io",
    "segment.io",
    "mixpanel.com",
    "posthog.com",
    "tile.openstreetmap.org",
    "api.mapbox.com",
)


def _make_app(tmp_path: Path):
    settings = Settings(
        api_token=TOKEN,
        data_dir=tmp_path / "app_data",
    )
    app = create_app(settings)
    return app, settings


def _wire_hermetic_stores(client: TestClient) -> None:
    store = KeyringCredentialStore(backend=InMemorySecretBackend())
    client.app.state.gmail_store = store
    client.app.state.gmail_service = GmailService(store)
    exp_store = GoogleExportCredentialStore(backend=InMemorySecretBackend())
    client.app.state.export_google_store = exp_store
    client.app.state.export_registry = create_default_registry(exp_store)


# ── 1. Tauri CSP, Capabilities & Frontend Bundle Remote-URL Scan ──────────────────


def test_tauri_config_and_capabilities_lockdown() -> None:
    conf_path = REPO_ROOT / "src-tauri" / "tauri.conf.json"
    cap_path = REPO_ROOT / "src-tauri" / "capabilities" / "default.json"
    conf = json.loads(conf_path.read_text(encoding="utf-8"))
    caps = json.loads(cap_path.read_text(encoding="utf-8"))

    # Strict CSP: connect-src restricted strictly to local backend / IPC
    csp: str = conf["app"]["security"]["csp"]
    assert "default-src 'self'" in csp
    connect_match = re.search(r"connect-src\s+([^;]+)", csp)
    assert connect_match is not None
    connect_tokens = connect_match.group(1).split()
    allowed_connect = {"'self'", "ipc:", "http://ipc.localhost", "http://127.0.0.1:*"}
    assert set(connect_tokens).issubset(allowed_connect), f"Unexpected connect-src tokens: {connect_tokens}"

    # No updater plugin
    plugins = conf.get("plugins") or {}
    assert "updater" not in plugins

    # WebView2 dead loopback proxy blocks stray browser network requests
    win = conf["app"]["windows"][0]
    assert "--proxy-server=http://127.0.0.1:9" in (win.get("additionalBrowserArgs") or "")

    # Capabilities deny-all by default: only core:default and dialog:allow-open
    perms = set(caps.get("permissions") or [])
    assert perms == {"core:default", "dialog:allow-open"}, f"Unexpected Tauri permissions: {perms}"


def test_frontend_source_and_dist_have_no_remote_asset_urls() -> None:
    index_html = (REPO_ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"https?://", index_html, re.IGNORECASE), "Remote URL found in frontend/index.html"

    dist_dir = REPO_ROOT / "frontend" / "dist"
    if not dist_dir.exists():
        pytest.skip("frontend/dist not built yet")

    dist_html = (dist_dir / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"https?://", dist_html, re.IGNORECASE), "Remote URL found in frontend/dist/index.html"

    # Scan our own frontend source files for any banned remote domains or external asset loads
    for src_file in (REPO_ROOT / "frontend" / "src").rglob("*"):
        if src_file.suffix not in (".ts", ".tsx", ".css"):
            continue
        src_text = src_file.read_text(encoding="utf-8", errors="ignore")
        for domain in BANNED_REMOTE_DOMAINS:
            assert domain not in src_text.lower(), f"Banned remote domain '{domain}' found in {src_file.name}"

    # Scan built JS/CSS bundles strictly with zero exceptions for any remote asset loads or telemetry/CDN/tile domains.
    for asset in dist_dir.rglob("*"):
        if asset.suffix not in (".js", ".css", ".html"):
            continue
        text = asset.read_text(encoding="utf-8", errors="ignore")
        for domain in BANNED_REMOTE_DOMAINS:
            assert domain not in text.lower(), f"Banned remote domain '{domain}' found in {asset.name}"
        assert not re.search(r"@import\s+url\(['\"]?https?://", text, re.IGNORECASE), f"Remote @import in {asset.name}"
        assert not re.search(r"<script[^>]+src=['\"]https?://", text, re.IGNORECASE), f"Remote script in {asset.name}"
        assert not re.search(r"<link[^>]+href=['\"]https?://", text, re.IGNORECASE), f"Remote link in {asset.name}"


# ── 2. Log Scrubbing (no employee data or secrets) ────────────────────────────────


def test_logs_contain_no_employee_data_or_secrets(tmp_path: Path) -> None:
    app, settings = _make_app(tmp_path)
    configure_logging(settings.data_dir / "logs", "INFO")
    log_file = settings.data_dir / "logs" / "backend.log"

    with TestClient(app, base_url="http://127.0.0.1") as client:
        _wire_hermetic_stores(client)
        # Import sample CSV containing synthetic employee names
        r = client.post("/api/v1/imports", headers=HEADERS, json={"path": str(SAMPLE_DIR / "kpi_q1_emp_id.csv")})
        assert r.status_code == 200
        r = client.put("/api/v1/settings", headers=HEADERS, json={"auto_accept_mappings": True})
        assert r.status_code == 200
        r = client.post("/api/v1/processing/run", headers=HEADERS)
        assert r.status_code == 200
        r = client.post("/api/v1/reports/generate", headers=HEADERS, json={"format": "xlsx"})
        assert r.status_code in (200, 201)

    sensitive_strings = [
        "Asha Testperson",
        "Ben Sample",
        "Priya Demo",
        TOKEN,
    ]

    log_text = log_file.read_text(encoding="utf-8", errors="ignore") if log_file.is_file() else ""
    for secret in sensitive_strings:
        assert secret not in log_text, f"Sensitive string '{secret}' leaked into app.log"

    with app.state.session_factory() as s:
        activity_msgs = [row.message for row in s.scalars(select(ActivityLog)).all()]
    combined_activity = "\n".join(activity_msgs)
    for secret in sensitive_strings:
        assert secret not in combined_activity, f"Sensitive string '{secret}' leaked into activity_log"


# ── 3. Storage Inventory, Retention & Delete Everything ───────────────────────────


def test_retention_controls_and_delete_everything(tmp_path: Path) -> None:
    app, settings = _make_app(tmp_path)
    sample_copy = tmp_path / "original_kpi_q1.csv"
    shutil.copy2(SAMPLE_DIR / "kpi_q1_emp_id.csv", sample_copy)

    with TestClient(app, base_url="http://127.0.0.1") as client:
        _wire_hermetic_stores(client)
        imp = client.post("/api/v1/imports", headers=HEADERS, json={"path": str(sample_copy)}).json()
        import_id = imp["id"]
        client.put("/api/v1/settings", headers=HEADERS, json={"auto_accept_mappings": True})
        client.post("/api/v1/processing/run", headers=HEADERS)
        assert client.post("/api/v1/reports/generate", headers=HEADERS, json={"format": "xlsx"}).status_code in (200, 201)

        # Storage inventory shows data & per-file processed count
        inv = client.get("/api/v1/privacy/storage", headers=HEADERS).json()
        assert inv["counts"]["kpi_records"] > 0
        assert inv["reports_file_count"] >= 1
        assert any(pf["import_id"] == import_id for pf in inv["processed_files"])

        # Per-file delete removes that file's KPI records
        del_one = client.delete(f"/api/v1/privacy/processed/file/{import_id}", headers=HEADERS)
        assert del_one.status_code == 200
        assert del_one.json()["kpi_records_deleted"] > 0
        inv_after = client.get("/api/v1/privacy/storage", headers=HEADERS).json()
        assert inv_after["counts"]["kpi_records"] == 0

        # Re-process and generate another report, then test Delete Reports & Clear Logs
        client.post("/api/v1/processing/run", headers=HEADERS)
        assert client.post("/api/v1/reports/generate", headers=HEADERS, json={"format": "xlsx"}).status_code in (200, 201)
        assert client.delete("/api/v1/privacy/reports", headers=HEADERS).status_code == 200
        assert client.get("/api/v1/privacy/storage", headers=HEADERS).json()["reports_file_count"] == 0
        assert client.delete("/api/v1/privacy/logs", headers=HEADERS).status_code == 200

        # Delete everything rejects wrong confirmation
        bad = client.request("DELETE", "/api/v1/privacy/everything", headers=HEADERS, json={"confirm": "nope"})
        assert bad.status_code == 400

        # Delete everything succeeds with exact confirmation
        good = client.request(
            "DELETE",
            "/api/v1/privacy/everything",
            headers=HEADERS,
            json={"confirm": "DELETE EVERYTHING"},
        )
        assert good.status_code == 200
        assert good.json()["status"] == "deleted"

        inv_final = client.get("/api/v1/privacy/storage", headers=HEADERS).json()
        assert inv_final["counts"]["imported_files"] == 0
        assert inv_final["counts"]["kpi_records"] == 0
        assert inv_final["counts"]["report_history"] == 0
        assert inv_final["reports_file_count"] == 0
        assert inv_final["attachments_file_count"] == 0

    # Original source file outside app_data is NEVER touched
    assert sample_copy.is_file()


# ── 4. No-Retention Mode (reports written, zero cleaned datasets in DB) ───────────


def test_no_retention_mode_leaves_only_reports(tmp_path: Path) -> None:
    app, settings = _make_app(tmp_path)
    watch_dir = tmp_path / "watched"
    watch_dir.mkdir()
    shutil.copy2(SAMPLE_DIR / "kpi_q1_emp_id.csv", watch_dir / "kpi_q1_emp_id.csv")

    with TestClient(app, base_url="http://127.0.0.1") as client:
        _wire_hermetic_stores(client)
        # Turn ON no_retention_mode (keeping file hashes + job history initially)
        r = client.put(
            "/api/v1/settings",
            headers=HEADERS,
            json={"no_retention_mode": True, "record_file_hashes": True, "record_job_history": True},
        )
        assert r.status_code == 200
        assert r.json()["no_retention_mode"] is True

        # Create watched folder + automation recipe with auto_accept_threshold=0.5
        wf = client.post("/api/v1/watched-folders", headers=HEADERS, json={"path": str(watch_dir)}).json()
        recipe = client.post(
            "/api/v1/automation/recipes",
            headers=HEADERS,
            json={
                "name": "No-Retention Recipe",
                "sources": {"watched_folder_ids": [wf["id"]], "gmail": {"enabled": False}},
                "processing": {"auto_accept_threshold": 0.5},
                "outputs": {"formats": ["xlsx", "html"]},
                "schedule": {"enabled": False},
            },
        ).json()

        run_recipe(app.state.session_factory, settings.data_dir, recipe["id"])

        # Reports MUST exist on disk
        reports = list((settings.data_dir / "reports").rglob("*.xlsx"))
        htmls = list((settings.data_dir / "reports").rglob("*.html"))
        assert len(reports) >= 1 and reports[0].stat().st_size > 0
        assert len(htmls) >= 1 and htmls[0].stat().st_size > 0

        # Cleaned datasets / issues / cleaning logs MUST be empty in SQLite
        with app.state.session_factory() as s:
            assert s.scalar(select(func.count()).select_from(KpiRecord)) == 0
            assert s.scalar(select(func.count()).select_from(CleaningLogEntry)) == 0
            assert s.scalar(select(func.count()).select_from(DataQualityIssueRow)) == 0
            # Job history & file hashes are recorded when those toggles are ON
            assert (s.scalar(select(func.count()).select_from(AutomationRun)) or 0) >= 1
            assert (s.scalar(select(func.count()).select_from(ReportHistory)) or 0) >= 1

        # Now turn OFF record_file_hashes and record_job_history as well, clear prior metadata, and run again
        with app.state.session_factory.begin() as s:
            s.query(AutomationRun).delete()
            s.query(AutomationRunItem).delete()
            s.query(ReportHistory).delete()
            s.query(ImportedFile).delete()

        client.put(
            "/api/v1/settings",
            headers=HEADERS,
            json={"no_retention_mode": True, "record_file_hashes": False, "record_job_history": False},
        )
        run_recipe(app.state.session_factory, settings.data_dir, recipe["id"])

        # New reports generated, and ZERO metadata rows left in DB
        assert len(list((settings.data_dir / "reports").rglob("*.xlsx"))) >= 2
        with app.state.session_factory() as s:
            assert s.scalar(select(func.count()).select_from(KpiRecord)) == 0
            assert s.scalar(select(func.count()).select_from(ImportedFile)) == 0
            assert s.scalar(select(func.count()).select_from(AutomationRunItem)) == 0
            assert s.scalar(select(func.count()).select_from(AutomationRun)) == 0
            assert s.scalar(select(func.count()).select_from(ReportHistory)) == 0


# ── 5. Offline Mode Enforcement (Gmail + Cloud Exports + Scheduled Jobs) ──────────


def test_offline_mode_blocks_gmail_and_scheduled_cloud_recipe(tmp_path: Path) -> None:
    app, settings = _make_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        _wire_hermetic_stores(client)
        client.put("/api/v1/settings", headers=HEADERS, json={"offline_mode": True})

        # Gmail search blocked in Offline mode
        r = client.post("/api/v1/gmail/search", headers=HEADERS, json={})
        assert r.status_code == 403
        assert "offline" in r.text.lower()

        # Scheduled Gmail-only recipe skips cleanly without any network call
        recipe = client.post(
            "/api/v1/automation/recipes",
            headers=HEADERS,
            json={
                "name": "Offline Gmail Recipe",
                "sources": {"gmail": {"enabled": True, "senders": ["hr@example.com"]}, "watched_folder_ids": []},
                "schedule": {"enabled": True, "kind": "interval", "minutes": 60},
            },
        ).json()
        run_id = run_recipe(app.state.session_factory, settings.data_dir, recipe["id"], trigger_type="schedule")
        with app.state.session_factory() as s:
            run = s.get(AutomationRun, run_id)
            assert run is not None
            assert run.status == "skipped_offline"


def test_restrict_directory_to_current_user(tmp_path: Path) -> None:
    import getpass
    import os
    import stat
    import subprocess
    import sys

    target = tmp_path / "restricted_dir"
    ok, detail = restrict_directory_to_current_user(target)
    assert ok is True, detail
    assert target.is_dir()
    if sys.platform == "win32":
        user = os.environ.get("USERNAME") or getpass.getuser()
        acl_out = subprocess.check_output(["icacls", str(target)], text=True)
        assert user.lower() in acl_out.lower(), f"Expected current user '{user}' in ACL: {acl_out}"
        assert "(I)" not in acl_out, f"Expected inherited ACLs removed: {acl_out}"
    else:
        assert stat.S_IMODE(target.stat().st_mode) == 0o700


def test_reports_dir_defaults_to_desktop_intek_pi_reports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import REPORTS_FOLDER_NAME, resolve_reports_dir

    fake_home = tmp_path / "home"
    fake_desktop = fake_home / "Desktop"
    fake_desktop.mkdir(parents=True)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("INTEK_REPORTS_DIR", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    resolved = resolve_reports_dir(tmp_path / "app_data")
    assert resolved == fake_desktop / REPORTS_FOLDER_NAME
    assert resolved.name == "INTEK-PI Reports"

    # Custom user-chosen directory overrides default Desktop folder
    custom = tmp_path / "My Custom Reports"
    assert resolve_reports_dir(tmp_path / "app_data", str(custom)) == custom

    # End-to-end report generation writes into the user's chosen folder & marker file
    app, _settings = _make_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        _wire_hermetic_stores(client)
        r = client.put(
            "/api/v1/settings",
            headers=HEADERS,
            json={"reports_output_dir": str(custom), "auto_accept_mappings": True},
        )
        assert r.status_code == 200
        assert r.json()["reports_output_dir"] == str(custom)
        assert (_settings.data_dir / "reports_dir.txt").read_text(encoding="utf-8") == str(custom)
        client.post("/api/v1/imports", headers=HEADERS, json={"path": str(SAMPLE_DIR / "kpi_q1_emp_id.csv")})
        client.post("/api/v1/processing/run", headers=HEADERS)
        rep = client.post("/api/v1/reports/generate", headers=HEADERS, json={"format": "xlsx"})
        assert rep.status_code == 200
        out_path = Path(rep.json()["output_path"])
        assert out_path.is_file()
        assert custom.resolve() in out_path.resolve().parents
