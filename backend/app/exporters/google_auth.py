"""Separate Google OAuth 2.0 credential store for Cloud Exports (M8A).

Completely isolated from Gmail's keyring (`com.intek.intekpi.exports.google`).
Minimal scopes: `drive.file` (per-file access only to files INTEK-PI creates),
`spreadsheets` (Google Sheets / Looker Studio), and `bigquery` (BigQuery loads).
Enforces `check_egress` on every outbound call.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

import keyring
import requests
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from app.core.network import check_egress
from app.integrations.gmail.credentials import (
    SecretBackend,
    load_bundled_google_client_config,
    validate_client_config,
)

log = logging.getLogger("kpi.exporters.auth")

EXPORT_KEYRING_SERVICE = "com.intek.intekpi.exports.google"
KEY_CLIENT_CONFIG = "oauth_client_config"
KEY_TOKEN_BUNDLE = "oauth_token_bundle"

GOOGLE_EXPORT_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/bigquery",
)


class ExportAuthError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class GoogleExportCredentialStore:
    """Stores Google Export OAuth client config and tokens in the OS credential manager."""

    def __init__(self, backend: SecretBackend | None = None, service_name: str = EXPORT_KEYRING_SERVICE) -> None:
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

    def _set_json(self, key: str, val: dict[str, Any]) -> None:
        self._backend.set_password(self._service, key, json.dumps(val))

    def _delete(self, key: str) -> None:
        try:
            self._backend.delete_password(self._service, key)
        except Exception:
            pass

    def save_client_config(self, raw_config: dict[str, Any]) -> dict[str, Any]:
        clean = validate_client_config(raw_config)
        self._set_json(KEY_CLIENT_CONFIG, clean)
        return clean

    def load_client_config(self) -> dict[str, Any] | None:
        return self._get_json(KEY_CLIENT_CONFIG) or load_bundled_google_client_config()

    def save_token_bundle(self, creds: Credentials, *, account_email: str | None = None) -> None:
        bundle = {
            "token": creds.token,
            "refresh_token": creds.refresh_token,
            "token_uri": creds.token_uri,
            "client_id": creds.client_id,
            "client_secret": creds.client_secret,
            "scopes": list(creds.scopes or GOOGLE_EXPORT_SCOPES),
            "expiry": creds.expiry.isoformat() if creds.expiry else None,
            "account_email": account_email,
        }
        self._set_json(KEY_TOKEN_BUNDLE, bundle)

    def load_token_bundle(self) -> dict[str, Any] | None:
        return self._get_json(KEY_TOKEN_BUNDLE)

    def clear_tokens(self) -> None:
        self._delete(KEY_TOKEN_BUNDLE)

    def clear_all(self) -> None:
        self._delete(KEY_TOKEN_BUNDLE)
        self._delete(KEY_CLIENT_CONFIG)

    def status_dict(self) -> dict[str, Any]:
        cfg = self.load_client_config()
        bundle = self.load_token_bundle()
        return {
            "connected": bundle is not None and bool(bundle.get("refresh_token") or bundle.get("token")),
            "has_client_config": cfg is not None,
            "account_email": (bundle or {}).get("account_email"),
            "scopes": list((bundle or {}).get("scopes") or GOOGLE_EXPORT_SCOPES),
        }

    def load_credentials(self, *, offline_mode: bool) -> Credentials:
        bundle = self.load_token_bundle()
        if not bundle:
            raise ExportAuthError("not_connected", "Google Cloud export account is not connected. Connect it in Integrations.")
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
            scopes=bundle.get("scopes") or list(GOOGLE_EXPORT_SCOPES),
            expiry=expiry,
        )
        if not creds.valid:
            if not creds.refresh_token:
                raise ExportAuthError("needs_reauth", "Google export token expired. Reconnect in Integrations.")
            check_egress("oauth2.googleapis.com", offline_mode=offline_mode)
            try:
                creds.refresh(GoogleAuthRequest())
                self.save_token_bundle(creds, account_email=bundle.get("account_email"))
            except RefreshError as exc:
                self.clear_tokens()
                raise ExportAuthError(
                    "needs_reauth",
                    "Google export authorization expired or was revoked. Open Integrations and click 'Sign in with Google' to reconnect.",
                ) from exc
        return creds


def run_google_export_oauth(client_config: dict[str, Any], *, offline_mode: bool) -> Credentials:
    check_egress("accounts.google.com", offline_mode=offline_mode)
    check_egress("oauth2.googleapis.com", offline_mode=offline_mode)
    flow = InstalledAppFlow.from_client_config(
        client_config,
        scopes=list(GOOGLE_EXPORT_SCOPES),
        autogenerate_code_verifier=True,
    )
    return flow.run_local_server(
        host="127.0.0.1",
        port=0,
        access_type="offline",
        prompt="consent",
        open_browser=True,
        success_message="INTEK-PI connected to Google Exports (Sheets / BigQuery / Looker Studio). You may close this tab.",
    )


def revoke_export_token(token: str, *, offline_mode: bool) -> bool:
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
        return False
