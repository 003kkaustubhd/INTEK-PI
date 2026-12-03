"""Generic Read-Only IMAP over TLS email connector (v1.1 universal fallback).

Uses Python stdlib `imaplib.IMAP4_SSL` + `email` with `select(mailbox, readonly=True)`
(IMAP EXAMINE) so INTEK-PI NEVER modifies, deletes, or marks messages as read.
Credentials (host, port, email, app_password) live in the OS credential manager.
"""

from __future__ import annotations

import email
import imaplib
from email.header import decode_header
from pathlib import Path
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.core.app_settings import log_activity, now_iso
from app.core.network import check_imap_egress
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

IMAP_KEYRING_SERVICE = "com.intek.intekpi.imap"
KEY_IMAP_CONFIG = "imap_config"


def _decode_mime_header(raw: str | None) -> str:
    if not raw:
        return ""
    parts = decode_header(raw)
    out: list[str] = []
    for text, enc in parts:
        if isinstance(text, bytes):
            out.append(text.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(text))
    return "".join(out).strip()


class ImapEmailSource:
    provider_id = "imap"

    def __init__(
        self,
        *,
        backend: Any | None = None,
        imap_factory: Callable[[str, int], Any] | None = None,
    ) -> None:
        self._store = KeyringJsonStore(IMAP_KEYRING_SERVICE, backend=backend)
        self._imap_factory = imap_factory or (lambda host, port: imaplib.IMAP4_SSL(host, port, timeout=20))

    def status(self, *, offline_mode: bool = False) -> dict[str, Any]:
        cfg = self._store.get_json(KEY_IMAP_CONFIG)
        return {
            "provider": self.provider_id,
            "connected": cfg is not None,
            "account_email": (cfg or {}).get("email"),
            "host": (cfg or {}).get("host"),
            "port": (cfg or {}).get("port", 993),
            "mailbox": (cfg or {}).get("mailbox", "INBOX"),
            "offline_mode": offline_mode,
        }

    def clear_all(self) -> None:
        self._store.delete(KEY_IMAP_CONFIG)

    def connect(
        self,
        *,
        host: str,
        port: int,
        email_address: str,
        app_password: str,
        mailbox: str = "INBOX",
        offline_mode: bool,
    ) -> dict[str, Any]:
        clean_host = host.strip()
        clean_email = email_address.strip()
        if not clean_host or not clean_email or not app_password:
            raise EmailSourceError("invalid_config", "IMAP host, email address, and app password are required.")
        check_imap_egress(clean_host, offline_mode=offline_mode, configured_host=clean_host)
        try:
            conn = self._imap_factory(clean_host, int(port))
            try:
                conn.login(clean_email, app_password)
                typ, _ = conn.select(mailbox or "INBOX", readonly=True)
                if typ != "OK":
                    raise EmailSourceError("mailbox_error", f"Could not open mailbox '{mailbox}' in read-only mode.")
            finally:
                try:
                    conn.logout()
                except Exception:
                    pass
        except EmailSourceError:
            raise
        except Exception as exc:
            raise EmailSourceError("auth_failed", f"IMAP TLS login failed: {exc}") from exc

        self._store.set_json(
            KEY_IMAP_CONFIG,
            {
                "host": clean_host,
                "port": int(port),
                "email": clean_email,
                "app_password": app_password,
                "mailbox": mailbox or "INBOX",
            },
        )
        return self.status(offline_mode=offline_mode)

    def disconnect(self) -> dict[str, Any]:
        self.clear_all()
        return self.status(offline_mode=False)

    def _open_readonly(self, *, offline_mode: bool) -> tuple[Any, dict[str, Any]]:
        cfg = self._store.get_json(KEY_IMAP_CONFIG)
        if not cfg:
            raise EmailSourceError("not_connected", "IMAP account is not connected.")
        check_imap_egress(cfg["host"], offline_mode=offline_mode, configured_host=cfg["host"])
        conn = self._imap_factory(cfg["host"], int(cfg.get("port", 993)))
        conn.login(cfg["email"], cfg["app_password"])
        conn.select(cfg.get("mailbox") or "INBOX", readonly=True)
        return conn, cfg

    def search(
        self,
        *,
        sender: str | None = None,
        subject: str | None = None,
        max_results: int = 20,
        offline_mode: bool,
    ) -> EmailSearchResult:
        conn, _ = self._open_readonly(offline_mode=offline_mode)
        try:
            criteria: list[str] = []
            if sender and sender.strip():
                criteria.extend(["FROM", f'"{sender.strip()}"'])
            if subject and subject.strip():
                criteria.extend(["SUBJECT", f'"{subject.strip()}"'])
            if not criteria:
                criteria = ["ALL"]
            typ, data = conn.uid("search", None, *criteria)
            if typ != "OK" or not data or not data[0]:
                return EmailSearchResult(provider=self.provider_id, messages=[])

            uids = data[0].split()
            uids = list(reversed(uids))[:max_results]
            messages: list[EmailMessageMeta] = []

            for uid_b in uids:
                uid_str = uid_b.decode("ascii", errors="ignore")
                ftyp, fdata = conn.uid("fetch", uid_str, "(BODY.PEEK[])")
                if ftyp != "OK" or not fdata or not isinstance(fdata[0], tuple):
                    continue
                msg = email.message_from_bytes(fdata[0][1])
                atts: list[EmailAttachmentMeta] = []
                idx = 0
                for part in msg.walk():
                    fname = part.get_filename()
                    if not fname:
                        continue
                    decoded_name = _decode_mime_header(fname)
                    payload = part.get_payload(decode=True) or b""
                    atts.append(
                        EmailAttachmentMeta(
                            attachment_id=f"{uid_str}:{idx}",
                            filename=decoded_name,
                            mime_type=part.get_content_type() or "application/octet-stream",
                            size_bytes=len(payload),
                            supported=is_supported_filename(decoded_name),
                        )
                    )
                    idx += 1
                if not atts:
                    continue
                messages.append(
                    EmailMessageMeta(
                        provider=self.provider_id,
                        message_id=uid_str,
                        sender=_decode_mime_header(msg.get("From")),
                        subject=_decode_mime_header(msg.get("Subject")),
                        received_at=str(msg.get("Date") or ""),
                        attachments=atts,
                    )
                )
            return EmailSearchResult(provider=self.provider_id, messages=messages)
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def download_attachments(
        self,
        *,
        targets: list[dict[str, str]],
        session: Session,
        data_dir: Path,
        offline_mode: bool,
        auto_ingest: bool = True,
    ) -> list[dict[str, Any]]:
        conn, _ = self._open_readonly(offline_mode=offline_mode)
        results: list[dict[str, Any]] = []
        try:
            for t in targets:
                uid_str = str(t["message_id"])
                att_id = str(t["attachment_id"])
                want_idx = int(att_id.split(":")[-1]) if ":" in att_id else 0
                ftyp, fdata = conn.uid("fetch", uid_str, "(BODY.PEEK[])")
                if ftyp != "OK" or not fdata or not isinstance(fdata[0], tuple):
                    results.append({"message_id": uid_str, "attachment_id": att_id, "status": "failed", "error": "Message fetch failed"})
                    continue
                msg = email.message_from_bytes(fdata[0][1])
                cur_idx = 0
                matched = False
                for part in msg.walk():
                    fname = part.get_filename()
                    if not fname:
                        continue
                    if cur_idx == want_idx:
                        matched = True
                        decoded_name = _decode_mime_header(fname)
                        payload = part.get_payload(decode=True) or b""
                        digest = sha256_bytes(payload)
                        dest = safe_attachment_path(data_dir, self.provider_id, uid_str, decoded_name)
                        dest.write_bytes(payload)
                        import_id = None
                        status = "downloaded"
                        if auto_ingest:
                            ing = ingest(str(dest), session, data_dir)
                            import_id = ing.import_id
                            status = "imported" if ing.status in ("imported", "duplicate") else ing.status
                        ts = now_iso()
                        dl = GmailDownload(
                            message_id=f"imap:{uid_str}",
                            attachment_id=att_id,
                            thread_id=None,
                            sender=_decode_mime_header(msg.get("From")),
                            subject=_decode_mime_header(msg.get("Subject")),
                            received_at=str(msg.get("Date") or ""),
                            filename=decoded_name,
                            mime_type=part.get_content_type() or "application/octet-stream",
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
                                "message_id": uid_str,
                                "attachment_id": att_id,
                                "filename": decoded_name,
                                "status": status,
                                "import_id": import_id,
                                "local_path": str(dest),
                            }
                        )
                        break
                    cur_idx += 1
                if not matched:
                    results.append({"message_id": uid_str, "attachment_id": att_id, "status": "failed", "error": "Attachment not found"})
            if results:
                log_activity(session, "email", f"Downloaded {len(results)} attachment(s) via read-only IMAP")
            return results
        finally:
            try:
                conn.logout()
            except Exception:
                pass
