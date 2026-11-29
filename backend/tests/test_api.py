from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from app.core.config import ConfigError, Settings
from app.core.logging import RedactingFilter
from app.main import create_app

from .conftest import AUTH, TOKEN


def test_health_requires_token(client):
    assert client.get("/api/v1/health").status_code == 401


def test_every_endpoint_rejects_missing_and_wrong_token(client):
    for method, path in (
        ("get", "/api/v1/health"),
        ("get", "/api/v1/settings"),
        ("put", "/api/v1/settings"),
        ("get", "/api/v1/overview"),
    ):
        assert getattr(client, method)(path).status_code == 401
        bad = {"Authorization": "Bearer " + "x" * 48}
        assert getattr(client, method)(path, headers=bad).status_code == 401


def test_rejects_non_bearer_scheme(client):
    assert client.get("/api/v1/health", headers={"Authorization": f"Basic {TOKEN}"}).status_code == 401


def test_health_ok_with_token(client):
    r = client.get("/api/v1/health", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"] == {"ok": True, "journal_mode": "wal", "schema_version": 2}
    assert body["uptime_seconds"] >= 0


def test_docs_and_openapi_are_not_exposed(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_unknown_route_is_404(client):
    assert client.get("/api/v1/nope", headers=AUTH).status_code == 404


def test_non_loopback_host_header_rejected(settings):
    with TestClient(create_app(settings), base_url="http://evil.example") as c:
        assert c.get("/api/v1/health", headers=AUTH).status_code == 400


def test_cors_allows_app_origin_only(client):
    ok = client.options(
        "/api/v1/health",
        headers={"Origin": "http://localhost:1420", "Access-Control-Request-Method": "GET"},
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:1420"
    bad = client.options(
        "/api/v1/health",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in bad.headers


def test_config_requires_strong_token(monkeypatch, tmp_path):
    monkeypatch.setenv("KPI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("KPI_API_TOKEN", raising=False)
    with pytest.raises(ConfigError):
        Settings.from_env()
    monkeypatch.setenv("KPI_API_TOKEN", "short")
    with pytest.raises(ConfigError):
        Settings.from_env()
    monkeypatch.setenv("KPI_API_TOKEN", TOKEN)
    assert Settings.from_env().api_token == TOKEN


def test_settings_repr_hides_token(settings):
    assert TOKEN not in repr(settings)


def test_log_redaction():
    f = RedactingFilter(secrets=(TOKEN,))
    rec = logging.LogRecord("x", logging.INFO, "", 0, f"auth Bearer abc.def and raw {TOKEN}", (), None)
    f.filter(rec)
    out = rec.getMessage()
    assert TOKEN not in out and "abc.def" not in out
    assert "[REDACTED]" in out


def test_request_log_has_no_query_string_or_token(client, caplog):
    with caplog.at_level(logging.INFO, logger="kpi.api"):
        client.get("/api/v1/health?employee=Jane+Doe", headers=AUTH)
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "/api/v1/health" in text
    assert "Jane" not in text and "employee=" not in text and TOKEN not in text
