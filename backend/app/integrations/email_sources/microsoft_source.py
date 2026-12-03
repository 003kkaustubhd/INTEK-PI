"""Microsoft 365 / Outlook read-only email connector via Microsoft Graph API v1.0 (v1.1).

Uses OAuth 2.0 Authorization Code + PKCE (zero extra packages: stdlib + requests),
strictly read-only scope `Mail.Read offline_access User.Read`, tokens stored in OS keyring,
and `check_egress` enforced before every request (blocked whenever Offline mode is ON).
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import secrets
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any, Callable

import requests
from sqlalchemy.orm import Session

from app.core.app_settings import log_activity, now_iso
from app.core.network import check_egress
from app.database.models import GmailDownload
from app.importers.watcher import ingest
from app.integrations.email_sources.base import (
    EmailAttachmentMeta,
    EmailMessageMeta,
    EmailSearchResult,
    EmailSourceError,
    KeyringJsonStore,
    is_supported_filename,
    safe_attachment_path,
    sha256_bytes,
)

MS_KEYRING_SERVICE = "com.intek.intekpi.microsoft"
KEY_MS_CONFIG = "ms_client_config"
KEY_MS_TOKENS = "ms_token_bundle"
MS_SCOPES = "Mail.Read User.Read offline_access"
GRAPH_BASE = "https://graph.microsoft.com/v1.0"


class Microsoft365EmailSource:
    provider_id = "microsoft365"

    def __init__(
        self,
        *,
        backend: Any | None = None,
        http_get: Callable[..., Any] | None = None,
        http_post: Callable[..., Any] | None = None,
    ) -> None:
        self._store = KeyringJsonStore(MS_KEYRING_SERVICE, backend=backend)
        self._http_get = http_get or requests.get
        self._http_post = http_post or requests.post

    def status(self, *, offline_mode: bool = False) -> dict[str, Any]:
        cfg = self._store.get_json(KEY_MS_CONFIG)
        tok = self._store.get_json(KEY_MS_TOKENS)
        return {
            "provider": self.provider_id,
            "has_client_config": cfg is not None and bool(cfg.get("client_id")),
            "connected": tok is not None and bool(tok.get("access_token") or tok.get("refresh_token")),
            "account_email": (tok or {}).get("account_email"),
            "tenant_id": (cfg or {}).get("tenant_id", "common"),
            "offline_mode": offline_mode,
        }

    def save_client_config(self, *, client_id: str, tenant_id: str = "common") -> dict[str, Any]:
        cid = client_id.strip()
        tid = (tenant_id or "common").strip()
        if not cid:
            raise EmailSourceError("invalid_config", "Microsoft Entra App client_id is required.")
        self._store.set_json(KEY_MS_CONFIG, {"client_id": cid, "tenant_id": tid})
        return self.status()

    def clear_all(self) -> None:
        self._store.delete(KEY_MS_TOKENS)
        self._store.delete(KEY_MS_CONFIG)

    def disconnect(self) -> dict[str, Any]:
        self._store.delete(KEY_MS_TOKENS)
        return self.status()

    def connect(self, *, offline_mode: bool) -> dict[str, Any]:
        cfg = self._store.get_json(KEY_MS_CONFIG)
        if not cfg or not cfg.get("client_id"):
            raise EmailSourceError("no_client_config", "Configure your Microsoft Entra Application (client_id) first.")
        check_egress("login.microsoftonline.com", offline_mode=offline_mode)
        check_egress("graph.microsoft.com", offline_mode=offline_mode)

        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        state = secrets.token_urlsafe(24)

        received: dict[str, str] = {}

        class _CallbackHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if qs.get("state", [""])[0] == state and "code" in qs:
                    received["code"] = qs["code"][0]
                    body = b"<html><body><h3>INTEK-PI connected to Microsoft 365 (read-only). You may close this tab.</h3></body></html>"
                else:
                    received["error"] = qs.get("error_description", ["Authorization cancelled or invalid state."])[0]
                    body = b"<html><body><h3>Microsoft 365 sign-in did not complete. You may close this tab.</h3></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), _CallbackHandler)
        server.timeout = 180
        port = server.server_address[1]
        redirect_uri = f"http://127.0.0.1:{port}/callback"
        tenant = cfg.get("tenant_id") or "common"

        auth_url = (
            f"https://login.microsoftonline.com/{urllib.parse.quote(tenant)}/oauth2/v2.0/authorize?"
            + urllib.parse.urlencode(
                {
                    "client_id": cfg["client_id"],
                    "response_type": "code",
                    "redirect_uri": redirect_uri,
                    "response_mode": "query",
                    "scope": MS_SCOPES,
                    "state": state,
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                }
            )
        )
        webbrowser.open(auth_url)
        try:
            server.handle_request()
        finally:
            server.server_close()

        if "code" not in received:
            raise EmailSourceError("auth_failed", received.get("error", "Microsoft 365 sign-in timed out."))

        token_url = f"https://login.microsoftonline.com/{urllib.parse.quote(tenant)}/oauth2/v2.0/token"
        resp = self._http_post(
            token_url,
            data={
                "client_id": cfg["client_id"],
                "grant_type": "authorization_code",
                "code": received["code"],
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
                "scope": MS_SCOPES,
            },
            timeout=20,
        )
        if resp.status_code != 200:
            raise EmailSourceError("token_exchange_failed", f"Microsoft token exchange failed (HTTP {resp.status_code}).")
        tdata = resp.json()
        access_token = tdata["access_token"]
        me_resp = self._http_get(
            f"{GRAPH_BASE}/me?$select=mail,userPrincipalName",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        account_email = None
        if me_resp.status_code == 200:
            me = me_resp.json()
            account_email = me.get("mail") or me.get("userPrincipalName")

        self._store.set_json(
            KEY_MS_TOKENS,
            {
                "access_token": access_token,
                "refresh_token": tdata.get("refresh_token"),
                "expires_at": int(time.time()) + int(tdata.get("expires_in", 3600)) - 60,
                "account_email": account_email,
            },
        )
        return self.status(offline_mode=offline_mode)

    def _valid_access_token(self, *, offline_mode: bool) -> str:
        tok = self._store.get_json(KEY_MS_TOKENS)
        cfg = self._store.get_json(KEY_MS_CONFIG)
        if not tok or not cfg:
            raise EmailSourceError("not_connected", "Microsoft 365 account is not connected.")
        if tok.get("access_token") and int(tok.get("expires_at") or 0) > int(time.time()):
            return str(tok["access_token"])
        if not tok.get("refresh_token"):
            self._store.delete(KEY_MS_TOKENS)
            raise EmailSourceError("needs_reauth", "Microsoft 365 session expired. Sign in again.")
        check_egress("login.microsoftonline.com", offline_mode=offline_mode)
        tenant = cfg.get("tenant_id") or "common"
        resp = self._http_post(
            f"https://login.microsoftonline.com/{urllib.parse.quote(tenant)}/oauth2/v2.0/token",
            data={
                "client_id": cfg["client_id"],
                "grant_type": "refresh_token",
                "refresh_token": tok["refresh_token"],
                "scope": MS_SCOPES,
            },
            timeout=20,
        )
        if resp.status_code != 200:
            self._store.delete(KEY_MS_TOKENS)
            raise EmailSourceError("needs_reauth", "Microsoft 365 authorization expired or was revoked.")
        tdata = resp.json()
        tok["access_token"] = tdata["access_token"]
        if tdata.get("refresh_token"):
            tok["refresh_token"] = tdata["refresh_token"]
        tok["expires_at"] = int(time.time()) + int(tdata.get("expires_in", 3600)) - 60
        self._store.set_json(KEY_MS_TOKENS, tok)
        return str(tok["access_token"])

    def search(
        self,
        *,
        sender: str | None = None,
        subject: str | None = None,
        max_results: int = 20,
        offline_mode: bool,
    ) -> EmailSearchResult:
        check_egress("graph.microsoft.com", offline_mode=offline_mode)
        token = self._valid_access_token(offline_mode=offline_mode)
        headers = {"Authorization": f"Bearer {token}"}
        filters = ["hasAttachments eq true"]
        if sender and sender.strip():
            safe_s = sender.strip().replace("'", "''")
            filters.append(f"from/emailAddress/address eq '{safe_s}'")
        if subject and subject.strip():
            safe_sub = subject.strip().replace("'", "''")
            filters.append(f"contains(subject,'{safe_sub}')")

        params = {
            "$filter": " and ".join(filters),
            "$top": str(max_results),
            "$select": "id,subject,from,receivedDateTime,bodyPreview",
            "$expand": "attachments($select=id,name,contentType,size)",
        }
        resp = self._http_get(f"{GRAPH_BASE}/me/messages", headers=headers, params=params, timeout=20)
        if resp.status_code != 200:
            raise EmailSourceError("graph_error", f"Microsoft Graph search failed (HTTP {resp.status_code}).")
        data = resp.json()
        messages: list[EmailMessageMeta] = []
        for item in data.get("value") or []:
            atts: list[EmailAttachmentMeta] = []
            for a in item.get("attachments") or []:
                fname = str(a.get("name") or "")
                if not fname:
                    continue
                atts.append(
                    EmailAttachmentMeta(
                        attachment_id=str(a.get("id") or ""),
                        filename=fname,
                        mime_type=str(a.get("contentType") or "application/octet-stream"),
                        size_bytes=int(a.get("size") or 0),
                        supported=is_supported_filename(fname),
                    )
                )
            if not atts:
                continue
            from_addr = ((item.get("from") or {}).get("emailAddress") or {}).get("address") or ""
            messages.append(
                EmailMessageMeta(
                    provider=self.provider_id,
                    message_id=str(item.get("id") or ""),
                    sender=str(from_addr),
                    subject=str(item.get("subject") or ""),
                    received_at=str(item.get("receivedDateTime") or ""),
                    snippet=str(item.get("bodyPreview") or ""),
                    attachments=atts,
                )
            )
        return EmailSearchResult(provider=self.provider_id, messages=messages)

    def download_attachments(
        self,
        *,
        targets: list[dict[str, str]],
        session: Session,
        data_dir: Path,
        offline_mode: bool,
        auto_ingest: bool = True,
    ) -> list[dict[str, Any]]:
        check_egress("graph.microsoft.com", offline_mode=offline_mode)
        token = self._valid_access_token(offline_mode=offline_mode)
        headers = {"Authorization": f"Bearer {token}"}
        results: list[dict[str, Any]] = []
        for t in targets:
            mid = str(t["message_id"])
            aid = str(t["attachment_id"])
            resp = self._http_get(
                f"{GRAPH_BASE}/me/messages/{urllib.parse.quote(mid)}/attachments/{urllib.parse.quote(aid)}",
                headers=headers,
                timeout=25,
            )
            if resp.status_code != 200:
                results.append({"message_id": mid, "attachment_id": aid, "status": "failed", "error": f"HTTP {resp.status_code}"})
                continue
            adata = resp.json()
            fname = str(adata.get("name") or t.get("filename") or "attachment.bin")
            raw_b64 = adata.get("contentBytes") or ""
            payload = base64.b64decode(raw_b64) if raw_b64 else b""
            digest = sha256_bytes(payload)
            dest = safe_attachment_path(data_dir, self.provider_id, mid, fname)
            dest.write_bytes(payload)
            import_id = None
            status = "downloaded"
            if auto_ingest:
                ing = ingest(str(dest), session, data_dir)
                import_id = ing.import_id
                status = "imported" if ing.status in ("imported", "duplicate") else ing.status
            ts = now_iso()
            dl = GmailDownload(
                message_id=f"ms365:{mid}",
                attachment_id=aid,
                thread_id=None,
                sender=str(t.get("sender") or ""),
                subject=str(t.get("subject") or ""),
                received_at=str(t.get("received_at") or ""),
                filename=fname,
                mime_type=str(adata.get("contentType") or "application/octet-stream"),
                size_bytes=len(payload),
                sha256=digest,
                local_path=str(dest),
                import_id=import_id,
                status=status,
                created_at=ts,
                updated_at=ts,
            )
            session.add(dl)
            session.flush()
            results.append(
                {
                    "message_id": mid,
                    "attachment_id": aid,
                    "filename": fname,
                    "status": status,
                    "import_id": import_id,
                    "local_path": str(dest),
                }
            )
        if results:
            log_activity(session, "email", f"Downloaded {len(results)} attachment(s) via Microsoft 365")
        return results
