"""M9 Production tests: upgrade data preservation, redacted diagnostics export, sidecar & OCR detection."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import configure_logging
from app.database.engine import create_db_engine, init_database
from app.database.migrations import LATEST_VERSION
from app.importers.common import ParseContext
from app.importers.ocr import find_tesseract
from app.main import create_app
from app.scheduler.os_service import _worker_paths
from .conftest import InMemorySecretBackend

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = REPO_ROOT / "resources" / "sample_data"
TOKEN = "m9-prod-secret-token-0123456789abcdef0123456789"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def test_manual_upgrade_preserves_settings_and_data_across_migrations(tmp_path: Path) -> None:
    """Simulate upgrading an older v1 SQLite database to the latest schema without losing user settings or logs."""
    db_path = tmp_path / "intek_pi.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            PRAGMA user_version = 1;
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE activity_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL);
            INSERT INTO settings(key, value, updated_at) VALUES ('offline_mode', 'true', '2026-01-01T00:00:00+00:00');
            INSERT INTO settings(key, value, updated_at) VALUES ('reports_output_dir', '"D:/HR Reports"', '2026-01-01T00:00:00+00:00');
            INSERT INTO activity_log(ts, kind, message) VALUES ('2026-01-01T00:00:00+00:00', 'startup', 'v0.1.0 initial');
            """
        )
        conn.commit()
    finally:
        conn.close()

    # Running init_database (what the upgraded app does on startup) migrates v1 -> LATEST_VERSION cleanly
    engine = create_db_engine(db_path)
    version = init_database(engine)
    assert version == LATEST_VERSION
    engine.dispose()

    app = create_app(Settings(api_token=TOKEN, data_dir=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        s = client.get("/api/v1/settings", headers=HEADERS).json()
        assert s["offline_mode"] is True
        assert s["reports_output_dir"] == "D:/HR Reports"
        # New fields added in later versions receive safe defaults
        assert s["no_retention_mode"] is False
        assert s["record_file_hashes"] is True
        assert s["onboarding_completed"] is False


def test_diagnostic_bundle_strips_employee_names_emails_paths_and_tokens(tmp_path: Path) -> None:
    settings = Settings(api_token=TOKEN, data_dir=tmp_path / "app_data")
    configure_logging(settings.log_dir, "INFO")
    app = create_app(settings)

    with TestClient(app, base_url="http://127.0.0.1") as client:
        # Import & process real synthetic employee data
        client.put("/api/v1/settings", headers=HEADERS, json={"auto_accept_mappings": True})
        client.post("/api/v1/imports", headers=HEADERS, json={"path": str(SAMPLE_DIR / "kpi_q1_emp_id.csv")})
        client.post("/api/v1/processing/run", headers=HEADERS)

        # Inject a simulated noisy log line containing an employee name, email, username path, and token
        log_file = settings.log_dir / "backend.log"
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(
                f"\n2026-12-04 INFO test: Asha Testperson hr.manager@company.com "
                f"C:\\Users\\AliceSmith\\Desktop\\file.csv Bearer {TOKEN}\n"
            )

        resp = client.get("/api/v1/privacy/diagnostics", headers=HEADERS)
        assert resp.status_code == 200
        bundle = resp.json()
        dumped = json.dumps(bundle)

        assert bundle["app"] == "INTEK-PI"
        assert bundle["schema_version"] == LATEST_VERSION
        assert "Asha Testperson" not in dumped
        assert "hr.manager@company.com" not in dumped
        assert "AliceSmith" not in dumped
        assert TOKEN not in dumped
        assert "[REDACTED_EMAIL]" in dumped
        assert "<USER>" in dumped


def test_worker_paths_prefers_packaged_sidecar_when_configured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_worker = tmp_path / "intek-pi-worker.exe"
    fake_worker.write_bytes(b"stub")
    monkeypatch.setenv("INTEK_WORKER_BIN", str(fake_worker))

    cwd, exe, args_str, argv = _worker_paths(tmp_path / "data")
    assert cwd == tmp_path
    assert exe == str(fake_worker)
    assert "-m app.scheduler.worker" not in args_str
    assert argv[0] == str(fake_worker)


def test_find_tesseract_detects_bundled_binary_next_to_executable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    fake_exe = tmp_path / "intek-pi-backend.exe"
    fake_exe.write_bytes(b"stub")
    tess_dir = tmp_path / "tesseract"
    tess_dir.mkdir()
    tess_bin = tess_dir / ("tesseract.exe" if sys.platform == "win32" else "tesseract")
    tess_bin.write_bytes(b"stub")

    monkeypatch.setattr(sys, "executable", str(fake_exe))
    monkeypatch.delenv("KPI_TESSERACT", raising=False)
    found = find_tesseract()
    assert found == str(tess_bin)
