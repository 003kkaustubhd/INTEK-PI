"""Tests for in-app update checking and SHA-256-verified installer downloading."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from app.api.updates import parse_semver
from .conftest import AUTH


class _MockResp:
    def __init__(self, *, status_code: int = 200, json_data: Any = None, text: str = "", content: bytes = b"", headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self._json = json_data
        self.text = text
        self._content = content
        self.headers = headers or {}

    def json(self) -> Any:
        return self._json

    def iter_content(self, chunk_size: int = 65536):
        yield self._content


def test_parse_semver() -> None:
    assert parse_semver("v1.2.0") > parse_semver("1.1.1")
    assert parse_semver("v1.1.1") == parse_semver("1.1.1")
    assert parse_semver("1.0.9") < parse_semver("1.1.0")


def test_updates_check_offline_blocked_and_available(client) -> None:
    # 1. Offline mode blocks update checks with 403
    client.put("/api/v1/settings", headers=AUTH, json={"offline_mode": True})
    assert client.get("/api/v1/updates/check", headers=AUTH).status_code == 403
    client.put("/api/v1/settings", headers=AUTH, json={"offline_mode": False})

    # 2. Mock newer release
    def fake_get(url: str, **kwargs: Any) -> _MockResp:
        return _MockResp(
            json_data={
                "tag_name": "v9.9.9",
                "body": "Big release notes",
                "published_at": "2026-12-05T00:00:00Z",
                "assets": [
                    {
                        "name": "INTEK-PI_9.9.9_x64-setup.exe",
                        "size": 1024,
                        "browser_download_url": "https://github.com/003kkaustubhd/INTEK-PI/releases/download/v9.9.9/INTEK-PI_9.9.9_x64-setup.exe",
                    },
                    {
                        "name": "SHA256SUMS-windows.txt",
                        "size": 128,
                        "browser_download_url": "https://github.com/003kkaustubhd/INTEK-PI/releases/download/v9.9.9/SHA256SUMS-windows.txt",
                    },
                    {
                        "name": "INTEK-PI_9.9.9_amd64.AppImage",
                        "size": 2048,
                        "browser_download_url": "https://github.com/003kkaustubhd/INTEK-PI/releases/download/v9.9.9/INTEK-PI_9.9.9_amd64.AppImage",
                    },
                    {
                        "name": "SHA256SUMS-linux.txt",
                        "size": 128,
                        "browser_download_url": "https://github.com/003kkaustubhd/INTEK-PI/releases/download/v9.9.9/SHA256SUMS-linux.txt",
                    },
                ],
            }
        )

    client.app.state.updates_http_get = fake_get
    r = client.get("/api/v1/updates/check", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["update_available"] is True
    assert body["latest_version"] == "9.9.9"
    assert body["asset_name"] is not None
    assert body["checksums_url"] is not None


def test_updates_download_verifies_sha256_and_rejects_tampered_file(client) -> None:
    good_bytes = b"MZ-valid-installer-payload"
    good_sha = hashlib.sha256(good_bytes).hexdigest()

    def fake_get_good(url: str, **kwargs: Any) -> _MockResp:
        if "SHA256SUMS" in url:
            return _MockResp(text=f"{good_sha}  INTEK-PI_9.9.9_x64-setup.exe\n")
        return _MockResp(content=good_bytes)

    client.app.state.updates_http_get = fake_get_good
    ok = client.post(
        "/api/v1/updates/download",
        headers=AUTH,
        json={
            "asset_name": "INTEK-PI_9.9.9_x64-setup.exe",
            "asset_url": "https://github.com/003kkaustubhd/INTEK-PI/releases/download/v9.9.9/INTEK-PI_9.9.9_x64-setup.exe",
            "checksums_url": "https://github.com/003kkaustubhd/INTEK-PI/releases/download/v9.9.9/SHA256SUMS-windows.txt",
            "version": "9.9.9",
        },
    )
    assert ok.status_code == 200
    res = ok.json()
    assert res["verified"] is True
    assert res["sha256"] == good_sha
    assert Path(res["installer_path"]).is_file()

    # Now simulate a tampered binary -> MUST be rejected (400) and deleted from disk!
    def fake_get_tampered(url: str, **kwargs: Any) -> _MockResp:
        if "SHA256SUMS" in url:
            return _MockResp(text=f"{good_sha}  INTEK-PI_9.9.9_x64-setup.exe\n")
        return _MockResp(content=b"TAMPERED-MALICIOUS-BYTES")

    client.app.state.updates_http_get = fake_get_tampered
    bad = client.post(
        "/api/v1/updates/download",
        headers=AUTH,
        json={
            "asset_name": "INTEK-PI_9.9.9_x64-setup.exe",
            "asset_url": "https://github.com/003kkaustubhd/INTEK-PI/releases/download/v9.9.9/INTEK-PI_9.9.9_x64-setup.exe",
            "checksums_url": "https://github.com/003kkaustubhd/INTEK-PI/releases/download/v9.9.9/SHA256SUMS-windows.txt",
            "version": "9.9.9",
        },
    )
    assert bad.status_code == 400
    assert "SHA-256" in bad.text
    assert not Path(res["installer_path"]).exists()
