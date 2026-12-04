from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from app.database.engine import create_db_engine, init_database
from app.database.migrations import LATEST_VERSION
from app.main import create_app

from .conftest import AUTH


def test_settings_defaults(client):
    r = client.get("/api/v1/settings", headers=AUTH)
    assert r.status_code == 200
    assert r.json() == {
        "offline_mode": False,
        "auto_accept_mappings": False,
        "mapping_confidence_threshold": 0.8,
        "no_retention_mode": False,
        "record_file_hashes": True,
        "record_job_history": True,
        "reports_output_dir": "",
        "onboarding_completed": False,
        "looker_template_id": "",
        "check_updates_on_launch": True,
    }


def test_settings_round_trip(client):
    r = client.put("/api/v1/settings", json={"offline_mode": True}, headers=AUTH)
    assert r.status_code == 200 and r.json()["offline_mode"] is True
    assert client.get("/api/v1/settings", headers=AUTH).json()["offline_mode"] is True
    assert client.put("/api/v1/settings", json={"offline_mode": False}, headers=AUTH).json()["offline_mode"] is False


def test_settings_rejects_unknown_and_invalid(client):
    assert client.put("/api/v1/settings", json={"nope": 1}, headers=AUTH).status_code == 422
    assert client.put("/api/v1/settings", json={"offline_mode": "maybe"}, headers=AUTH).status_code == 422


def test_settings_persist_across_restart(settings):
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as first:
        first.put("/api/v1/settings", json={"offline_mode": True}, headers=AUTH)
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as second:
        assert second.get("/api/v1/settings", headers=AUTH).json()["offline_mode"] is True


def test_overview_has_real_zero_counters_and_gmail_not_configured(client):
    body = client.get("/api/v1/overview", headers=AUTH).json()
    assert body["counters"] == {
        "emails_imported": 0,
        "files_imported": 0,
        "documents_processed": 0,
        "reports_generated": 0,
        "scheduled_jobs": 0,
    }
    assert body["gmail"] == {"status": "not_configured"}
    assert body["offline_mode"] is False
    assert any("Backend started" in a["message"] for a in body["recent_activity"])


def test_settings_change_is_audited_without_values_of_free_text(client):
    client.put("/api/v1/settings", json={"offline_mode": True}, headers=AUTH)
    msgs = [a["message"] for a in client.get("/api/v1/overview", headers=AUTH).json()["recent_activity"]]
    assert "Settings changed: offline_mode" in msgs


def test_db_init_creates_wal_file_and_version(settings, client):
    assert settings.db_path.exists()
    con = sqlite3.connect(settings.db_path)
    try:
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert con.execute("PRAGMA user_version").fetchone()[0] == LATEST_VERSION
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        con.close()
    assert {"app_meta", "settings", "activity_log"} <= tables


def test_migration_is_idempotent(tmp_path):
    engine = create_db_engine(tmp_path / "x.db")
    assert init_database(engine) == LATEST_VERSION
    assert init_database(engine) == LATEST_VERSION  # second run is a no-op
    engine.dispose()


def test_engine_busy_timeout_set(tmp_path):
    engine = create_db_engine(tmp_path / "y.db")
    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA busy_timeout").scalar_one() == 5000
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
    engine.dispose()
