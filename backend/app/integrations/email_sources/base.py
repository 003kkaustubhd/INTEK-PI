"""Common interface and safe attachment helpers for pluggable read-only EmailSource connectors (v1.1)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {"csv", "tsv", "xlsx", "xlsm", "xls", "docx", "pdf", "sqlite", "sqlite3", "db", "sql", "json", "txt", "png", "jpg", "jpeg", "tif", "tiff"}
)


class EmailSourceError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class EmailAttachmentMeta:
    attachment_id: str
    filename: str
    mime_type: str
    size_bytes: int
    supported: bool


@dataclass
class EmailMessageMeta:
    provider: str
    message_id: str
    sender: str
    subject: str
    received_at: str
    snippet: str = ""
    attachments: list[EmailAttachmentMeta] = field(default_factory=list)


@dataclass
class EmailSearchResult:
    provider: str
    messages: list[EmailMessageMeta]
    next_page_token: str | None = None


def is_supported_filename(filename: str) -> bool:
    ext = Path(filename).suffix.lower().lstrip(".")
    return ext in SUPPORTED_EXTENSIONS


def safe_attachment_path(data_dir: Path, provider: str, message_id: str, filename: str) -> Path:
    base_dir = data_dir / "gmail_attachments" / provider
    base_dir.mkdir(parents=True, exist_ok=True)
    clean_name = re.sub(r"[^A-Za-z0-9._\-]+", "_", Path(filename).name).strip("._") or "attachment.bin"
    msg_hash = hashlib.sha256(message_id.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return base_dir / f"{msg_hash}_{clean_name}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class KeyringJsonStore:
    """Thin JSON-over-keyring wrapper with injectable backend for hermetic tests."""

    def __init__(self, service_name: str, *, backend: Any | None = None) -> None:
        self._service = service_name
        if backend is None:
            import keyring

            self._backend = keyring
        else:
            self._backend = backend

    def get_json(self, key: str) -> dict[str, Any] | None:
        import json

        raw = self._backend.get_password(self._service, key)
        if not raw:
            return None
        try:
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None

    def set_json(self, key: str, value: dict[str, Any]) -> None:
        import json

        self._backend.set_password(self._service, key, json.dumps(value))

    def delete(self, key: str) -> None:
        try:
            self._backend.delete_password(self._service, key)
        except Exception:
            pass
