"""M6B Gmail Connector tests (100% mocked Gmail API + in-memory keyring; zero real credentials or network)."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from googleapiclient.errors import HttpError

from app.integrations.gmail.credentials import (
    GMAIL_SCOPES,
    GmailAuthError,
    KeyringCredentialStore,
)
from app.integrations.gmail.service import (
    AttachmentTarget,
    GmailSearchParams,
    GmailService,
    build_gmail_query,
    execute_with_backoff,
    sanitize_filename,
    validate_attachment_type,
)
from tests.conftest import AUTH, InMemorySecretBackend

SAMPLES = Path(__file__).resolve().parents[2] / "resources" / "sample_data"

SAMPLE_CLIENT_CONFIG = {
    "installed": {
        "client_id": "1234567890-fakeclient.apps.googleusercontent.com",
        "client_secret": "fake-desktop-secret-not-real",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": ["http://localhost"],
    }
}


class _FakeReq:
    def __init__(self, fn):
        self._fn = fn

    def execute(self):
        return self._fn()


class _FakeGmailApi:
    """In-memory mock of googleapiclient Gmail v1 resource."""

    def __init__(self, pages: dict[str | None, dict], messages: dict[str, dict], attachments: dict[tuple[str, str], bytes]) -> None:
        self._pages = pages
        self._messages = messages
        self._attachments = attachments
        self.fail_once: set[tuple[str, str]] = set()
        self.email = "hr.test@example.com"

    def users(self):
        api = self

        class _Attachments:
            def get(self, userId, messageId, id):
                def _run():
                    if (messageId, id) in api.fail_once:
                        api.fail_once.remove((messageId, id))
                        raise RuntimeError("Transient network drop")
                    raw = api._attachments[(messageId, id)]
                    return {"data": base64.urlsafe_b64encode(raw).decode("ascii"), "size": len(raw)}
                return _FakeReq(_run)

        class _Messages:
            def list(self, userId, q="", maxResults=20, pageToken=None):
                return _FakeReq(lambda: api._pages.get(pageToken, {"messages": [], "resultSizeEstimate": 0}))

            def get(self, userId, id, format="full"):
                return _FakeReq(lambda: api._messages[id])

            def attachments(self):
                return _Attachments()

        class _Users:
            def getProfile(self, userId):
                return _FakeReq(lambda: {"emailAddress": api.email})

            def messages(self):
                return _Messages()

        return _Users()


def _valid_creds() -> Credentials:
    return Credentials(
        token="fake-access-token",
        refresh_token="fake-refresh-token",
        token_uri="https://oauth2.googleapis.com/token",
        client_id=SAMPLE_CLIENT_CONFIG["installed"]["client_id"],
        client_secret=SAMPLE_CLIENT_CONFIG["installed"]["client_secret"],
        scopes=list(GMAIL_SCOPES),
        expiry=datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1),
    )


def test_query_builder_filename_sanitization_and_type_validation() -> None:
    q = build_gmail_query(
        GmailSearchParams(
            sender="hr@example.com",
            subject="Monthly KPI Report",
            keywords="Q1",
            date_from="2026-01-01",
            date_to="2026-03-31",
            has_attachment=True,
            filename="kpi_q1.xlsx",
            raw_query="label:kpi",
        )
    )
    assert "from:hr@example.com" in q
    assert 'subject:"Monthly KPI Report"' in q
    assert "after:2026/01/01" in q
    assert "before:2026/03/31" in q
    assert "has:attachment" in q
    assert "filename:kpi_q1.xlsx" in q
    assert "label:kpi" in q

    # Path traversal stripped
    assert sanitize_filename("../../etc/passwd.csv") == "passwd.csv"
    assert sanitize_filename(r"C:\evil\..\kpi q1.xlsx") == "kpi_q1.xlsx"

    # Unsafe executables rejected; KPI documents accepted
    assert validate_attachment_type("kpi_q1.csv", "text/csv")[0] is True
    assert validate_attachment_type("payload.exe", "application/x-msdownload")[0] is False
    assert validate_attachment_type("script.ps1", "text/plain")[0] is False


def test_exponential_backoff_on_429_and_503() -> None:
    slept: list[float] = []
    calls = [0]

    def flaky():
        calls[0] += 1
        if calls[0] <= 2:
            status = 429 if calls[0] == 1 else 503
            raise HttpError(SimpleNamespace(status=status, reason="Retry"), b"rate limited")
        return {"ok": True}

    res = execute_with_backoff(flaky, base_delay=0.1, sleep_fn=slept.append)
    assert res == {"ok": True}
    assert calls[0] == 3
    assert len(slept) == 2
    assert slept[1] > slept[0]  # exponential increase


def test_token_refresh_failure_marks_needs_reauth() -> None:
    store = KeyringCredentialStore(backend=InMemorySecretBackend())
    expired = Credentials(
        token="expired-token",
        refresh_token="revoked-refresh-token",
        token_uri="https://oauth2.googleapis.com/token",
        client_id="cid",
        client_secret="csec",
        scopes=list(GMAIL_SCOPES),
        expiry=datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=2),
    )
    store.save_token_bundle(expired, account_email="hr@example.com", needs_reauth=False)

    with patch.object(Credentials, "refresh", side_effect=RefreshError("invalid_grant: Token has been expired or revoked")):
        with pytest.raises(GmailAuthError) as exc_info:
            store.load_credentials(offline_mode=False)

    assert exc_info.value.code == "needs_reauth"
    st = store.connection_status()
    assert st["status"] == "needs_reauth"
    assert st["reauth_reason"] is not None


def test_gmail_api_connect_search_pagination_dedup_resume_offline_and_disconnect(client) -> None:
    # Auth required on every Gmail endpoint
    assert client.get("/api/v1/gmail/status").status_code == 401
    assert client.post("/api/v1/gmail/search", json={}).status_code == 401
    assert client.post("/api/v1/gmail/download", json={"items": []}).status_code == 401

    csv_bytes = (SAMPLES / "kpi_q1_emp_id.csv").read_bytes()
    fake_api = _FakeGmailApi(
        pages={
            None: {"messages": [{"id": "m1"}], "nextPageToken": "page2", "resultSizeEstimate": 2},
            "page2": {"messages": [{"id": "m2"}], "resultSizeEstimate": 2},
        },
        messages={
            "m1": {
                "id": "m1",
                "threadId": "t1",
                "snippet": "Q1 KPI attached",
                "payload": {
                    "headers": [
                        {"name": "From", "value": "hr@example.com"},
                        {"name": "Subject", "value": "Q1 KPI Report"},
                        {"name": "Date", "value": "Mon, 02 Feb 2026 09:00:00 +0000"},
                    ],
                    "parts": [
                        {
                            "filename": "kpi_q1.csv",
                            "mimeType": "text/csv",
                            "body": {"attachmentId": "a1", "size": len(csv_bytes)},
                        },
                        {
                            "filename": "malware.exe",
                            "mimeType": "application/x-msdownload",
                            "body": {"attachmentId": "a_bad", "size": 1024},
                        },
                    ],
                },
            },
            "m2": {
                "id": "m2",
                "threadId": "t2",
                "snippet": "Duplicate Q1 copy",
                "payload": {
                    "headers": [
                        {"name": "From", "value": "hr@example.com"},
                        {"name": "Subject", "value": "Fwd: Q1 KPI Report"},
                        {"name": "Date", "value": "Tue, 03 Feb 2026 09:00:00 +0000"},
                    ],
                    "parts": [
                        {
                            "filename": "kpi_q1_dup.csv",
                            "mimeType": "text/csv",
                            "body": {"attachmentId": "a2", "size": len(csv_bytes)},
                        }
                    ],
                },
            },
        },
        attachments={("m1", "a1"): csv_bytes, ("m2", "a2"): csv_bytes},
    )

    revoked_tokens: list[str] = []
    client.app.state.gmail_service = GmailService(client.app.state.gmail_store, api_builder=lambda _c: fake_api, sleep_fn=lambda _: None)
    client.app.state.gmail_oauth_runner = lambda _cfg, offline_mode=False: _valid_creds()
    client.app.state.gmail_token_revoker = lambda tok, offline_mode=False: revoked_tokens.append(tok) or True

    # 1. Save BYO OAuth client JSON & Connect
    cfg_res = client.post("/api/v1/gmail/client-config", json={"client_config_json": json.dumps(SAMPLE_CLIENT_CONFIG)}, headers=AUTH)
    assert cfg_res.status_code == 200 and cfg_res.json()["has_client_config"] is True

    conn_res = client.post("/api/v1/gmail/connect", headers=AUTH)
    assert conn_res.status_code == 200
    assert conn_res.json()["status"] == "connected"
    assert conn_res.json()["account_email"] == "hr.test@example.com"
    assert client.get("/api/v1/overview", headers=AUTH).json()["gmail"]["status"] == "connected"

    # 2. Search page 1 & page 2 (pagination + attachment discovery before download)
    p1 = client.post("/api/v1/gmail/search", json={"sender": "hr@example.com"}, headers=AUTH)
    assert p1.status_code == 200
    assert len(p1.json()["messages"]) == 1
    assert p1.json()["next_page_token"] == "page2"
    atts_m1 = p1.json()["messages"][0]["attachments"]
    assert len(atts_m1) == 2
    assert atts_m1[0]["supported"] is True and atts_m1[1]["supported"] is False

    p2 = client.post("/api/v1/gmail/search", json={"sender": "hr@example.com", "page_token": "page2"}, headers=AUTH)
    assert p2.status_code == 200
    assert len(p2.json()["messages"]) == 1 and p2.json()["next_page_token"] is None

    # 3. Resumable download on failure: fail first attempt, succeed on retry
    fake_api.fail_once.add(("m1", "a1"))
    dl_fail = client.post(
        "/api/v1/gmail/download",
        json={"items": [{"message_id": "m1", "attachment_id": "a1", "filename": "kpi_q1.csv", "mime_type": "text/csv", "size_bytes": len(csv_bytes)}]},
        headers=AUTH,
    )
    assert dl_fail.status_code == 200
    assert dl_fail.json()[0]["status"] == "failed"

    # Retry succeeds and auto-ingests into Document Manager
    dl_ok = client.post(
        "/api/v1/gmail/download",
        json={
            "items": [
                {"message_id": "m1", "attachment_id": "a1", "filename": "kpi_q1.csv", "mime_type": "text/csv", "size_bytes": len(csv_bytes)},
                {"message_id": "m2", "attachment_id": "a2", "filename": "kpi_q1_dup.csv", "mime_type": "text/csv", "size_bytes": len(csv_bytes)},
                {"message_id": "m1", "attachment_id": "a_bad", "filename": "malware.exe", "mime_type": "application/x-msdownload", "size_bytes": 1024},
            ],
            "auto_ingest": True,
        },
        headers=AUTH,
    )
    assert dl_ok.status_code == 200
    statuses = {r["filename"]: r["status"] for r in dl_ok.json()}
    assert statuses["kpi_q1.csv"] == "imported"
    assert statuses["kpi_q1_dup.csv"] == "duplicate"  # SHA-256 dedupe skipped!
    assert statuses["malware.exe"] == "rejected"

    # History & Overview emails_imported counter updated
    hist = client.get("/api/v1/gmail/history", headers=AUTH).json()
    assert len(hist) == 3
    assert client.get("/api/v1/overview", headers=AUTH).json()["counters"]["emails_imported"] == 1

    # 4. Offline mode blocks Gmail search & download cleanly (HTTP 403)
    client.put("/api/v1/settings", json={"offline_mode": True}, headers=AUTH)
    assert client.post("/api/v1/gmail/search", json={"sender": "hr@example.com"}, headers=AUTH).status_code == 403
    client.put("/api/v1/settings", json={"offline_mode": False}, headers=AUTH)

    # 5. Disconnect revokes token and deletes local credentials
    disc = client.post("/api/v1/gmail/disconnect", headers=AUTH)
    assert disc.status_code == 200
    assert disc.json()["status"] == "not_configured"
    assert revoked_tokens == ["fake-refresh-token"]
    assert client.app.state.gmail_store.load_token_bundle() is None
