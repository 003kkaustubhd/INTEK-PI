"""v1.1 tests: Watch New Files Only, Read-Only IMAP, Microsoft 365 Graph API, and Looker Studio template ID."""

from __future__ import annotations

import base64
import email.message
import os
import time
from pathlib import Path
from typing import Any

from app.integrations.email_sources.imap_source import ImapEmailSource
from app.integrations.email_sources.microsoft_source import KEY_MS_TOKENS, Microsoft365EmailSource
from .conftest import AUTH, InMemorySecretBackend


def _sample_csv_bytes() -> bytes:
    return b"employee_id,employee_name,department,period,kpi_name,target,actual\nE1,Asha Testperson,Sales,2026-01,Revenue,100,115\n"


def test_watched_folder_watch_new_only_ignores_older_files(client, tmp_path: Path) -> None:
    drop = tmp_path / "busy_folder"
    drop.mkdir()
    old_file = drop / "old_kpi.csv"
    old_file.write_bytes(_sample_csv_bytes())
    # Backdate mtime by 10 minutes so it is strictly older than folder creation
    past = time.time() - 600
    os.utime(old_file, (past, past))

    r = client.post(
        "/api/v1/watched-folders",
        headers=AUTH,
        json={"path": str(drop), "watch_new_only": True, "include_patterns": ["*kpi*"]},
    )
    assert r.status_code == 200
    folder = r.json()
    assert folder["ignore_existing_before"] is not None
    assert folder["total_files"] == 0  # old file was ignored!

    # Now add a brand-new matching file and rescan
    new_file = drop / "new_kpi.csv"
    new_file.write_bytes(_sample_csv_bytes())
    future = time.time() + 5
    os.utime(new_file, (future, future))

    # Give stability tracker 0s check via rescan
    client.app.state.watcher.stability.stability_seconds = 0.0
    client.post(f"/api/v1/watched-folders/{folder['id']}/rescan", headers=AUTH)
    rescan = client.post(f"/api/v1/watched-folders/{folder['id']}/rescan", headers=AUTH)
    assert rescan.status_code == 200
    folders_after = client.get("/api/v1/watched-folders", headers=AUTH).json()
    updated = next(f for f in folders_after if f["id"] == folder["id"])
    assert updated["total_files"] == 1


class _FakeImapConn:
    def __init__(self, raw_email: bytes) -> None:
        self._raw = raw_email
        self.selected_readonly: list[bool] = []

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        assert user and password
        return "OK", [b"Logged in"]

    def select(self, mailbox: str = "INBOX", readonly: bool = False) -> tuple[str, list[bytes]]:
        self.selected_readonly.append(readonly)
        return "OK", [b"1"]

    def uid(self, cmd: str, *args: Any) -> tuple[str, list[Any]]:
        if cmd == "search":
            return "OK", [b"42"]
        if cmd == "fetch":
            return "OK", [(b"42 (RFC822 {123})", self._raw)]
        return "NO", []

    def logout(self) -> tuple[str, list[bytes]]:
        return "BYE", [b"Logged out"]


def test_imap_source_connect_readonly_search_download_offline_and_disconnect(client) -> None:
    msg = email.message.EmailMessage()
    msg["From"] = "hr@company.com"
    msg["Subject"] = "Q1 KPI Report"
    msg["Date"] = "Mon, 01 Dec 2026 09:00:00 +0000"
    msg.set_content("Attached is Q1 KPI.")
    msg.add_attachment(_sample_csv_bytes(), maintype="text", subtype="csv", filename="q1_kpi.csv")
    fake_conn = _FakeImapConn(msg.as_bytes())

    client.app.state.imap_source = ImapEmailSource(
        backend=InMemorySecretBackend(),
        imap_factory=lambda host, port: fake_conn,
    )

    # 1. Connect via TLS read-only EXAMINE
    r = client.post(
        "/api/v1/email-sources/imap/connect",
        headers=AUTH,
        json={"host": "imap.company.com", "port": 993, "email": "me@company.com", "app_password": "app-secret-password"},
    )
    assert r.status_code == 200
    assert r.json()["connected"] is True
    assert fake_conn.selected_readonly and all(fake_conn.selected_readonly)  # strictly read-only EXAMINE!

    # 2. Search attachments
    s = client.post("/api/v1/email-sources/imap/search", headers=AUTH, json={"sender": "hr@company.com"})
    assert s.status_code == 200
    msgs = s.json()["messages"]
    assert len(msgs) == 1
    assert msgs[0]["attachments"][0]["filename"] == "q1_kpi.csv"

    # 3. Download & auto-ingest
    att_id = msgs[0]["attachments"][0]["attachment_id"]
    dl = client.post(
        "/api/v1/email-sources/imap/download",
        headers=AUTH,
        json={"targets": [{"message_id": "42", "attachment_id": att_id}], "auto_ingest": True},
    )
    assert dl.status_code == 200
    assert dl.json()[0]["status"] in ("imported", "processed")
    assert dl.json()[0]["import_id"] is not None

    # 4. Offline mode blocks IMAP search with 403
    client.put("/api/v1/settings", headers=AUTH, json={"offline_mode": True})
    blocked = client.post("/api/v1/email-sources/imap/search", headers=AUTH, json={})
    assert blocked.status_code == 403
    client.put("/api/v1/settings", headers=AUTH, json={"offline_mode": False})

    # 5. Disconnect wipes credentials
    dc = client.post("/api/v1/email-sources/imap/disconnect", headers=AUTH)
    assert dc.status_code == 200
    assert dc.json()["connected"] is False


class _FakeResp:
    def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> dict[str, Any]:
        return self._payload


def test_microsoft365_source_config_search_download_offline_and_disconnect(client) -> None:
    def fake_get(url: str, **kwargs: Any) -> _FakeResp:
        if "/attachments/" in url:
            return _FakeResp(
                {
                    "id": "att-1",
                    "name": "ms_kpi.csv",
                    "contentType": "text/csv",
                    "contentBytes": base64.b64encode(_sample_csv_bytes()).decode("ascii"),
                }
            )
        return _FakeResp(
            {
                "value": [
                    {
                        "id": "msg-1",
                        "subject": "Monthly KPI",
                        "from": {"emailAddress": {"address": "hr@contoso.com"}},
                        "receivedDateTime": "2026-12-01T10:00:00Z",
                        "bodyPreview": "See attached",
                        "attachments": [{"id": "att-1", "name": "ms_kpi.csv", "contentType": "text/csv", "size": 120}],
                    }
                ]
            }
        )

    ms = Microsoft365EmailSource(backend=InMemorySecretBackend(), http_get=fake_get)
    client.app.state.ms365_source = ms

    # 1. Save Entra client_id & simulate signed-in token bundle
    cfg = client.post(
        "/api/v1/email-sources/microsoft/config",
        headers=AUTH,
        json={"client_id": "11111111-2222-3333-4444-555555555555", "tenant_id": "common"},
    )
    assert cfg.status_code == 200
    assert cfg.json()["has_client_config"] is True
    ms._store.set_json(
        KEY_MS_TOKENS,
        {
            "access_token": "fake-ms-access-token",
            "refresh_token": "fake-ms-refresh",
            "expires_at": int(time.time()) + 3600,
            "account_email": "manager@contoso.com",
        },
    )

    # 2. Search Graph Mail.Read
    sr = client.post("/api/v1/email-sources/microsoft/search", headers=AUTH, json={"sender": "hr@contoso.com"})
    assert sr.status_code == 200
    msgs = sr.json()["messages"]
    assert len(msgs) == 1
    assert msgs[0]["attachments"][0]["filename"] == "ms_kpi.csv"

    # 3. Download & auto-ingest
    dl = client.post(
        "/api/v1/email-sources/microsoft/download",
        headers=AUTH,
        json={"targets": [{"message_id": "msg-1", "attachment_id": "att-1", "filename": "ms_kpi.csv"}], "auto_ingest": True},
    )
    assert dl.status_code == 200
    assert dl.json()[0]["status"] in ("imported", "processed")

    # 4. Offline mode blocks Microsoft Graph search with 403
    client.put("/api/v1/settings", headers=AUTH, json={"offline_mode": True})
    assert client.post("/api/v1/email-sources/microsoft/search", headers=AUTH, json={}).status_code == 403
    client.put("/api/v1/settings", headers=AUTH, json={"offline_mode": False})

    # 5. Disconnect clears tokens
    dc = client.post("/api/v1/email-sources/microsoft/disconnect", headers=AUTH)
    assert dc.status_code == 200
    assert dc.json()["connected"] is False


def test_looker_template_id_round_trip(client) -> None:
    r = client.put("/api/v1/settings", headers=AUTH, json={"looker_template_id": "abc-123-template"})
    assert r.status_code == 200
    assert r.json()["looker_template_id"] == "abc-123-template"
