"""Resilient, read-only Gmail search and attachment-download service (M6B -> M7 hand-off).

Exposes resumable, idempotent `search(query)` and `fetch_attachments(...)` entry points.
Enforces `check_egress`, size limits, content-type/extension safety, SHA-256 deduplication,
and exponential backoff on HTTP 429 / 5xx errors. Never sends, modifies, or deletes mail.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.app_settings import log_activity, now_iso
from app.core.network import check_egress
from app.database.models import GmailDownload, ImportedFile
from app.importers.limits import Limits
from app.importers.watcher import ingest
from app.integrations.gmail.credentials import GmailAuthError, GmailError, KeyringCredentialStore

log = logging.getLogger("kpi.gmail.service")

_UNSAFE_EXTS: frozenset[str] = frozenset(
    {
        "exe", "dll", "bat", "cmd", "ps1", "vbs", "vbe", "js", "jse", "wsf", "wsh",
        "msi", "msp", "scr", "pif", "com", "cpl", "hta", "sh", "bash", "zsh", "jar", "app", "dmg",
    }
)
_SUPPORTED_EXTS: frozenset[str] = frozenset(
    {
        "csv", "tsv", "xlsx", "xlsm", "xls", "docx", "pdf",
        "sqlite", "sqlite3", "db", "sql", "json", "txt",
        "png", "jpg", "jpeg", "tif", "tiff",
    }
)
_UNSAFE_MIME_PREFIXES: tuple[str, ...] = (
    "application/x-msdownload",
    "application/x-executable",
    "application/x-sh",
    "application/x-bat",
    "application/javascript",
    "text/javascript",
)
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


@dataclass(frozen=True)
class GmailSearchParams:
    sender: str | None = None
    subject: str | None = None
    keywords: str | None = None
    date_from: str | None = None  # YYYY-MM-DD
    date_to: str | None = None  # YYYY-MM-DD
    has_attachment: bool = True
    filename: str | None = None
    raw_query: str | None = None


@dataclass(frozen=True)
class AttachmentInfo:
    attachment_id: str
    filename: str
    mime_type: str
    size_bytes: int
    supported: bool


@dataclass(frozen=True)
class EmailMessageInfo:
    message_id: str
    thread_id: str | None
    sender: str
    subject: str
    received_at: str
    snippet: str
    attachments: list[AttachmentInfo] = field(default_factory=list)


@dataclass(frozen=True)
class GmailSearchResult:
    query: str
    messages: list[EmailMessageInfo]
    next_page_token: str | None
    result_size_estimate: int


@dataclass(frozen=True)
class AttachmentTarget:
    message_id: str
    attachment_id: str
    filename: str
    mime_type: str | None = None
    size_bytes: int = 0
    thread_id: str | None = None
    sender: str | None = None
    subject: str | None = None
    received_at: str | None = None


def _quote_term(value: str) -> str:
    clean = value.strip().replace('"', "")
    if not clean:
        return ""
    return f'"{clean}"' if " " in clean else clean


def build_gmail_query(params: GmailSearchParams) -> str:
    """Translate structured search fields + optional raw query into a Gmail search string."""
    parts: list[str] = []
    if params.sender and params.sender.strip():
        parts.append(f"from:{_quote_term(params.sender)}")
    if params.subject and params.subject.strip():
        parts.append(f"subject:{_quote_term(params.subject)}")
    if params.keywords and params.keywords.strip():
        parts.append(params.keywords.strip())
    if params.date_from and params.date_from.strip():
        m = _DATE_RE.match(params.date_from.strip())
        if m:
            parts.append(f"after:{m.group(1)}/{m.group(2)}/{m.group(3)}")
    if params.date_to and params.date_to.strip():
        m = _DATE_RE.match(params.date_to.strip())
        if m:
            parts.append(f"before:{m.group(1)}/{m.group(2)}/{m.group(3)}")
    if params.has_attachment:
        parts.append("has:attachment")
    if params.filename and params.filename.strip():
        parts.append(f"filename:{_quote_term(params.filename)}")
    if params.raw_query and params.raw_query.strip():
        parts.append(params.raw_query.strip())
    return " ".join(parts).strip()


def sanitize_filename(name: str) -> str:
    """Strip path traversal and unsafe filesystem characters from an attachment filename."""
    base = Path(name.replace("\\", "/")).name
    base = base.strip().lstrip(".")
    cleaned = _SAFE_NAME_RE.sub("_", base)
    if not cleaned:
        cleaned = "attachment.bin"
    return cleaned[:160]


def validate_attachment_type(filename: str, mime_type: str | None) -> tuple[bool, str | None]:
    """Ensure attachment is a supported KPI document and never an executable or script."""
    ext = Path(filename).suffix.lower().lstrip(".")
    mime = (mime_type or "").lower().split(";")[0].strip()
    if ext in _UNSAFE_EXTS or any(mime.startswith(p) for p in _UNSAFE_MIME_PREFIXES):
        return False, f"Blocked potentially unsafe attachment type (.{ext or 'unknown'})."
    if ext not in _SUPPORTED_EXTS:
        return False, f"Unsupported attachment extension '.{ext or 'none'}'."
    return True, None


def execute_with_backoff(
    fn: Callable[[], Any],
    *,
    store: KeyringCredentialStore | None = None,
    max_retries: int = 4,
    base_delay: float = 0.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Any:
    """Execute a Gmail API request with exponential backoff on 429 / 5xx and clear auth handling."""
    attempt = 0
    while True:
        try:
            return fn()
        except HttpError as exc:
            status = getattr(exc.resp, "status", None)
            if status in (401, 403):
                reason = "Gmail authorization expired, was revoked, or lacks gmail.readonly permission. Reconnect Gmail."
                if status == 401 and store is not None:
                    store.mark_needs_reauth(reason)
                raise GmailAuthError("needs_reauth" if status == 401 else "forbidden", reason) from exc
            if status in (429, 500, 502, 503, 504) and attempt < max_retries:
                delay = base_delay * (2**attempt) + random.uniform(0.0, base_delay * 0.25)
                attempt += 1
                log.warning("Gmail API HTTP %s; retrying in %.2fs (attempt %s/%s)", status, delay, attempt, max_retries)
                sleep_fn(delay)
                continue
            raise GmailError("gmail_api_error", f"Gmail API returned HTTP {status or 'unknown'}.") from exc


def _extract_headers(payload: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for h in payload.get("headers") or []:
        name = str(h.get("name") or "").lower()
        if name in ("from", "subject", "date"):
            out[name] = str(h.get("value") or "")
    return out


def _extract_attachments(payload: dict[str, Any]) -> list[AttachmentInfo]:
    found: list[AttachmentInfo] = []

    def walk(part: dict[str, Any]) -> None:
        fname = str(part.get("filename") or "").strip()
        body = part.get("body") or {}
        att_id = body.get("attachmentId")
        if fname and att_id:
            mime = str(part.get("mimeType") or "application/octet-stream")
            size = int(body.get("size") or 0)
            ok, _ = validate_attachment_type(fname, mime)
            found.append(
                AttachmentInfo(
                    attachment_id=str(att_id),
                    filename=fname,
                    mime_type=mime,
                    size_bytes=size,
                    supported=ok,
                )
            )
        for child in part.get("parts") or []:
            walk(child)

    walk(payload)
    return found


class GmailService:
    """High-level Gmail API client exposing resumable, idempotent search() and fetch_attachments()."""

    def __init__(
        self,
        store: KeyringCredentialStore,
        *,
        api_builder: Callable[[Any], Any] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.store = store
        self._api_builder = api_builder or (lambda creds: build("gmail", "v1", credentials=creds, cache_discovery=False))
        self._sleep = sleep_fn

    def _client(self, *, offline_mode: bool) -> Any:
        check_egress("gmail.googleapis.com", offline_mode=offline_mode)
        creds = self.store.load_credentials(offline_mode=offline_mode)
        return self._api_builder(creds)

    def get_profile_email(self, creds: Any, *, offline_mode: bool) -> str | None:
        check_egress("gmail.googleapis.com", offline_mode=offline_mode)
        svc = self._api_builder(creds)
        profile = execute_with_backoff(
            lambda: svc.users().getProfile(userId="me").execute(),
            store=self.store,
            sleep_fn=self._sleep,
        )
        return profile.get("emailAddress")

    def search(
        self,
        query: GmailSearchParams | str,
        *,
        offline_mode: bool,
        page_token: str | None = None,
        max_results: int = 20,
    ) -> GmailSearchResult:
        """Resumable, paginated Gmail search with attachment discovery before download."""
        q_str = query if isinstance(query, str) else build_gmail_query(query)
        max_results = max(1, min(max_results, 100))
        svc = self._client(offline_mode=offline_mode)

        list_kwargs: dict[str, Any] = {"userId": "me", "q": q_str, "maxResults": max_results}
        if page_token:
            list_kwargs["pageToken"] = page_token

        listing = execute_with_backoff(
            lambda: svc.users().messages().list(**list_kwargs).execute(),
            store=self.store,
            sleep_fn=self._sleep,
        )

        messages: list[EmailMessageInfo] = []
        for stub in listing.get("messages") or []:
            mid = str(stub["id"])
            full = execute_with_backoff(
                lambda _mid=mid: svc.users().messages().get(userId="me", id=_mid, format="full").execute(),
                store=self.store,
                sleep_fn=self._sleep,
            )
            payload = full.get("payload") or {}
            hdrs = _extract_headers(payload)
            messages.append(
                EmailMessageInfo(
                    message_id=mid,
                    thread_id=full.get("threadId"),
                    sender=hdrs.get("from", ""),
                    subject=hdrs.get("subject", "(No subject)"),
                    received_at=hdrs.get("date", ""),
                    snippet=str(full.get("snippet") or ""),
                    attachments=_extract_attachments(payload),
                )
            )

        return GmailSearchResult(
            query=q_str,
            messages=messages,
            next_page_token=listing.get("nextPageToken"),
            result_size_estimate=int(listing.get("resultSizeEstimate") or len(messages)),
        )

    def fetch_attachments(
        self,
        targets: list[AttachmentTarget],
        session: Session,
        data_dir: Path,
        *,
        offline_mode: bool,
        auto_ingest: bool = False,
        limits: Limits | None = None,
    ) -> list[GmailDownload]:
        """Resumable, idempotent attachment downloader with size/type checks and SHA-256 dedupe."""
        lim = limits or Limits.from_env()
        dest_dir = data_dir / "gmail_attachments"
        dest_dir.mkdir(parents=True, exist_ok=True)
        svc = self._client(offline_mode=offline_mode)
        results: list[GmailDownload] = []

        for item in targets:
            ts = now_iso()
            safe_name = sanitize_filename(item.filename)
            existing = session.scalar(
                select(GmailDownload).where(
                    GmailDownload.message_id == item.message_id,
                    GmailDownload.attachment_id == item.attachment_id,
                )
            )
            # Idempotent skip if already successfully downloaded/imported/duplicate
            if existing is not None and existing.status in ("downloaded", "imported", "duplicate"):
                if auto_ingest and existing.status == "downloaded" and existing.local_path and Path(existing.local_path).is_file():
                    out = ingest(existing.local_path, session, data_dir, copy_to_storage=False)
                    existing.import_id = out.import_id
                    existing.status = "imported" if out.status in ("processed", "needs_review") else out.status
                    existing.updated_at = ts
                results.append(existing)
                continue

            row = existing or GmailDownload(
                message_id=item.message_id,
                thread_id=item.thread_id,
                attachment_id=item.attachment_id,
                sender=item.sender,
                subject=item.subject,
                received_at=item.received_at,
                filename=safe_name,
                mime_type=item.mime_type,
                size_bytes=item.size_bytes,
                status="downloading",
                created_at=ts,
                updated_at=ts,
            )
            if existing is None:
                session.add(row)
            row.updated_at = ts

            # Pre-download type & size checks
            ok_type, type_err = validate_attachment_type(safe_name, item.mime_type)
            if not ok_type:
                row.status = "rejected"
                row.error_code = "unsafe_or_unsupported_type"
                row.error_message = type_err
                session.flush()
                results.append(row)
                continue

            if item.size_bytes > lim.max_file_bytes:
                row.status = "rejected"
                row.error_code = "file_too_large"
                row.error_message = f"Attachment exceeds the {lim.max_file_bytes // (1024 * 1024)} MB limit."
                session.flush()
                results.append(row)
                continue

            try:
                att_resp = execute_with_backoff(
                    lambda _mid=item.message_id, _aid=item.attachment_id: svc.users()
                    .messages()
                    .attachments()
                    .get(userId="me", messageId=_mid, id=_aid)
                    .execute(),
                    store=self.store,
                    sleep_fn=self._sleep,
                )
                raw_b64 = att_resp.get("data") or ""
                raw_bytes = base64.urlsafe_b64decode(raw_b64.encode("ascii"))
            except GmailAuthError:
                row.status = "failed"
                row.error_code = "needs_reauth"
                row.error_message = "Gmail authorization expired or was revoked."
                session.flush()
                raise
            except Exception as exc:
                row.status = "failed"
                row.error_code = getattr(exc, "code", "download_failed")
                row.error_message = str(exc) or "Attachment download failed; retry to resume."
                session.flush()
                results.append(row)
                continue

            if len(raw_bytes) > lim.max_file_bytes:
                row.size_bytes = len(raw_bytes)
                row.status = "rejected"
                row.error_code = "file_too_large"
                row.error_message = f"Attachment exceeds the {lim.max_file_bytes // (1024 * 1024)} MB limit."
                session.flush()
                results.append(row)
                continue

            digest = hashlib.sha256(raw_bytes).hexdigest()
            row.size_bytes = len(raw_bytes)
            row.sha256 = digest

            # SHA-256 content-hash deduplication across Gmail downloads and Document Manager imports
            dup_imp = session.scalar(select(ImportedFile).where(ImportedFile.sha256 == digest))
            dup_dl = session.scalar(
                select(GmailDownload).where(
                    GmailDownload.sha256 == digest,
                    GmailDownload.id != row.id,
                    GmailDownload.status.in_(("downloaded", "imported")),
                )
            )
            if dup_imp is not None or dup_dl is not None:
                row.import_id = dup_imp.id if dup_imp is not None else (dup_dl.import_id if dup_dl else None)
                row.local_path = dup_dl.local_path if dup_dl else (dup_imp.path if dup_imp else None)
                row.status = "duplicate"
                row.error_code = None
                row.error_message = "Identical attachment content already downloaded or imported."
                session.flush()
                results.append(row)
                continue

            target_path = dest_dir / f"{digest[:16]}_{safe_name}"
            target_path.write_bytes(raw_bytes)
            row.local_path = str(target_path)
            row.error_code = None
            row.error_message = None

            if auto_ingest:
                out = ingest(target_path, session, data_dir, copy_to_storage=False)
                row.import_id = out.import_id
                row.status = "imported" if out.status in ("processed", "needs_review") else out.status
                row.error_code = out.error_code
                row.error_message = out.error_message
            else:
                row.status = "downloaded"

            log_activity(session, "gmail", f"Downloaded a Gmail attachment ({row.status})")
            session.flush()
            results.append(row)

        return results


def count_gmail_imported(session: Session) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(GmailDownload)
            .where(GmailDownload.status.in_(("downloaded", "imported")))
        )
        or 0
    )
