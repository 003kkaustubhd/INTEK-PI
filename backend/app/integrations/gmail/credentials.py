"""OS credential-manager (keyring) storage and OAuth 2.0 desktop PKCE flow for Gmail (M6B).

Never commits client secrets. Never logs tokens, secrets, or email addresses.
Strictly requests `gmail.readonly` only (inbound read-only) and enforces `check_egress`.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import keyring
import requests
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from app.core.network import check_egress

log = logging.getLogger("kpi.gmail.auth")

GMAIL_SCOPES: tuple[str, ...] = ("https://www.googleapis.com/auth/gmail.readonly",)
KEYRING_SERVICE = "com.intek.intekpi.gmail"
KEY_CLIENT_CONFIG = "oauth_client_config"
KEY_TOKEN_BUNDLE = "oauth_token_bundle"


class GmailError(Exception):
    """Base error for Gmail connector failures."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class GmailAuthError(GmailError):
    """Raised when Gmail is not connected, expired, or revoked."""


class SecretBackend(Protocol):
    def get_password(self, service_name: str, username: str) -> str | None: ...
    def set_password(self, service_name: str, username: str, password: str) -> None: ...
    def delete_password(self, service_name: str, username: str) -> None: ...


def validate_client_config(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate a Google Cloud Desktop OAuth client JSON structure."""
    if not isinstance(raw, dict):
        raise GmailError("invalid_client_config", "OAuth client config must be a JSON object.")
    installed = raw.get("installed")
    if not isinstance(installed, dict):
        raise GmailError(
            "invalid_client_config",
            "Expected a Google Cloud Desktop ('installed') OAuth client JSON.",
        )
    for req_key in ("client_id", "auth_uri", "token_uri"):
        val = installed.get(req_key)
        if not isinstance(val, str) or not val.strip():
            raise GmailError("invalid_client_config", f"Missing required field 'installed.{req_key}'.")
    return {
        "installed": {
            "client_id": installed["client_id"].strip(),
            "client_secret": str(installed.get("client_secret") or "").strip(),
            "auth_uri": installed["auth_uri"].strip(),
            "token_uri": installed["token_uri"].strip(),
            "redirect_uris": installed.get("redirect_uris") or ["http://localhost"],
            "project_id": str(installed.get("project_id") or "").strip(),
        }
    }


def load_bundled_google_client_config() -> dict[str, Any] | None:
    """Load an optional pre-bundled Desktop OAuth client JSON so end users never touch JSON files.

    Checks (in order):
    1. INTEK_GOOGLE_CLIENT_JSON env var (path to file or inline JSON)
    2. PyInstaller bundle path: <MEIPASS>/resources/config/google_oauth_client.json
    3. Repo path: <repo>/resources/config/google_oauth_client.json (gitignored)
    """
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("INTEK_TEST_ALLOW_BUNDLED_OAUTH"):
        return None
    env_val = (os.environ.get("INTEK_GOOGLE_CLIENT_JSON") or "").strip()
    if env_val:
        try:
            raw = json.loads(env_val) if env_val.startswith("{") else json.loads(Path(env_val).read_text(encoding="utf-8"))
            return validate_client_config(raw)
        except Exception:
            log.warning("Ignoring invalid INTEK_GOOGLE_CLIENT_JSON")

    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "resources" / "config" / "google_oauth_client.json")
    repo_root = Path(__file__).resolve().parents[4]
    candidates.append(repo_root / "resources" / "config" / "google_oauth_client.json")
    for p in candidates:
        if p.is_file():
            try:
                return validate_client_config(json.loads(p.read_text(encoding="utf-8")))
            except Exception:
                log.warning("Ignoring invalid bundled OAuth client file")
    return None


class KeyringCredentialStore:
    """Stores Gmail OAuth client config and tokens in the OS credential manager."""

    def __init__(self, backend: SecretBackend | None = None, service_name: str = KEYRING_SERVICE) -> None:
        self._backend: SecretBackend = backend or keyring
        self._service = service_name

    def _get_json(self, key: str) -> dict[str, Any] | None:
        raw = self._backend.get_password(self._service, key)
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None

    def _set_json(self, key: str, value: dict[str, Any]) -> None:
        self._backend.set_password(self._service, key, json.dumps(value))

    def _delete(self, key: str) -> None:
        try:
            self._backend.delete_password(self._service, key)
        except Exception:
            # Missing entry or backend-specific PasswordDeleteError is safe to ignore on cleanup.
            pass

    def save_client_config(self, raw_config: dict[str, Any]) -> dict[str, Any]:
        clean = validate_client_config(raw_config)
        self._set_json(KEY_CLIENT_CONFIG, clean)
        return clean

    def load_client_config(self) -> dict[str, Any] | None:
        return self._get_json(KEY_CLIENT_CONFIG) or load_bundled_google_client_config()

    def has_client_config(self) -> bool:
        return self.load_client_config() is not None

    def using_bundled_client(self) -> bool:
        return self._get_json(KEY_CLIENT_CONFIG) is None and load_bundled_google_client_config() is not None

    def save_token_bundle(
        self,
        creds: Credentials,
        *,
        account_email: str | None = None,
        needs_reauth: bool = False,
    ) -> None:
        bundle = {
            "token": creds.token,
            "refresh_token": creds.refresh_token,
            "token_uri": creds.token_uri,
            "client_id": creds.client_id,
            "client_secret": creds.client_secret,
            "scopes": list(creds.scopes or GMAIL_SCOPES),
            "expiry": creds.expiry.isoformat() if creds.expiry else None,
            "account_email": account_email,
            "needs_reauth": needs_reauth,
        }
        self._set_json(KEY_TOKEN_BUNDLE, bundle)

    def load_token_bundle(self) -> dict[str, Any] | None:
        return self._get_json(KEY_TOKEN_BUNDLE)

    def mark_needs_reauth(self, reason: str | None = None) -> None:
        bundle = self.load_token_bundle()
        if bundle is not None:
            bundle["needs_reauth"] = True
            bundle["reauth_reason"] = reason
            self._set_json(KEY_TOKEN_BUNDLE, bundle)

    def clear_tokens(self) -> None:
        self._delete(KEY_TOKEN_BUNDLE)

    def clear_all(self) -> None:
        self._delete(KEY_TOKEN_BUNDLE)
        self._delete(KEY_CLIENT_CONFIG)

    def connection_status(self) -> dict[str, Any]:
        client_cfg = self.load_client_config()
        bundle = self.load_token_bundle()
        if bundle is None:
            status = "not_configured"
        elif bundle.get("needs_reauth") or not bundle.get("refresh_token"):
            status = "needs_reauth"
        else:
            status = "connected"
        client_id = (client_cfg or {}).get("installed", {}).get("client_id")
        return {
            "status": status,
            "has_client_config": client_cfg is not None,
            "client_id_hint": f"...{client_id[-16:]}" if client_id and len(client_id) > 16 else client_id,
            "account_email": (bundle or {}).get("account_email"),
            "scopes": list((bundle or {}).get("scopes") or GMAIL_SCOPES),
            "reauth_reason": (bundle or {}).get("reauth_reason") if status == "needs_reauth" else None,
        }

    def load_credentials(self, *, offline_mode: bool) -> Credentials:
        """Load credentials and refresh access token if expired (respecting offline_mode)."""
        bundle = self.load_token_bundle()
        if not bundle:
            raise GmailAuthError("not_connected", "Gmail is not connected. Connect an account in Email Manager first.")
        if bundle.get("needs_reauth"):
            raise GmailAuthError(
                "needs_reauth",
                bundle.get("reauth_reason") or "Gmail access expired or was revoked. Please reconnect your account.",
            )

        expiry = None
        if bundle.get("expiry"):
            try:
                dt = datetime.fromisoformat(bundle["expiry"])
                expiry = dt.replace(tzinfo=None) if dt.tzinfo else dt
            except ValueError:
                expiry = None

        creds = Credentials(
            token=bundle.get("token"),
            refresh_token=bundle.get("refresh_token"),
            token_uri=bundle.get("token_uri") or "https://oauth2.googleapis.com/token",
            client_id=bundle.get("client_id"),
            client_secret=bundle.get("client_secret"),
            scopes=bundle.get("scopes") or list(GMAIL_SCOPES),
            expiry=expiry,
        )

        if not creds.valid:
            if not creds.refresh_token:
                self.mark_needs_reauth("No refresh token available. Please reconnect Gmail.")
                raise GmailAuthError("needs_reauth", "No refresh token available. Please reconnect Gmail.")
            check_egress("oauth2.googleapis.com", offline_mode=offline_mode)
            try:
                creds.refresh(GoogleAuthRequest())
                self.save_token_bundle(creds, account_email=bundle.get("account_email"), needs_reauth=False)
            except RefreshError as exc:
                msg = "Gmail access expired or was revoked (e.g. 7-day testing token or password change). Reconnect Gmail."
                self.mark_needs_reauth(msg)
                log.warning("Gmail token refresh failed; marked needs_reauth")
                raise GmailAuthError("needs_reauth", msg) from exc
        return creds


def run_oauth_desktop_flow(client_config: dict[str, Any], *, offline_mode: bool) -> Credentials:
    """Run OAuth 2.0 installed-app loopback + PKCE flow in the system browser."""
    check_egress("accounts.google.com", offline_mode=offline_mode)
    check_egress("oauth2.googleapis.com", offline_mode=offline_mode)
    flow = InstalledAppFlow.from_client_config(
        client_config,
        scopes=list(GMAIL_SCOPES),
        autogenerate_code_verifier=True,
    )
    creds = flow.run_local_server(
        host="127.0.0.1",
        port=0,
        access_type="offline",
        prompt="consent",
        open_browser=True,
        success_message="INTEK-PI connected to Gmail (read-only). You may close this tab.",
    )
    return creds


def revoke_google_token(token: str, *, offline_mode: bool) -> bool:
    """Best-effort revocation via Google's OAuth2 revoke endpoint."""
    try:
        check_egress("oauth2.googleapis.com", offline_mode=offline_mode)
        resp = requests.post(
            "https://oauth2.googleapis.com/revoke",
            params={"token": token},
            headers={"content-type": "application/x-www-form-urlencoded"},
            timeout=10,
        )
        return resp.status_code == 200
    except Exception:
        log.info("Best-effort token revocation skipped or failed; local credentials still removed")
        return False
