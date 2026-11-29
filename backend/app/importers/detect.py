"""Decide what a file really is from its CONTENT. The extension is only a hint and a mismatch is a warning."""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from app.importers.base import (
    CorruptFile,
    EmptyFile,
    FileTooLarge,
    ParseWarning,
    PasswordProtected,
    UnsafeFile,
    UnsupportedFileType,
)
from app.importers.limits import Limits

ALLOWED_EXTENSIONS: dict[str, set[str]] = {
    "csv": {".csv", ".tsv", ".txt"},
    "xlsx": {".xlsx", ".xlsm"},
    "xls": {".xls"},
    "docx": {".docx"},
    "pdf": {".pdf"},
    "sqlite": {".sqlite", ".sqlite3", ".db", ".db3"},
    "sql": {".sql"},
    "json": {".json"},
    "txt": {".txt", ".log", ".text", ".md"},
    "image": {".png", ".jpg", ".jpeg", ".tif", ".tiff"},
}

_OLE2 = bytes.fromhex("D0CF11E0A1B11AE1")
_ENCRYPTED = "EncryptedPackage".encode("utf-16le")
_SQL_LINE = re.compile(
    r"(?im)^\s*(create\s+table|insert\s+into|drop\s+table|alter\s+table|create\s+index|pragma\s|begin\s+transaction|commit\s*;)"
)


@dataclass
class Detection:
    kind: str
    reason: str
    warnings: list[ParseWarning] = field(default_factory=list)
    has_macros: bool = False


def _scan_for(path: Path, needles: list[bytes], chunk: int = 1 << 20) -> set[bytes]:
    found: set[bytes] = set()
    keep = max(len(n) for n in needles)
    tail = b""
    with path.open("rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            data = tail + block
            for n in needles:
                if n in data:
                    found.add(n)
            tail = data[-keep:]
    return found


def check_zip_safety(path: Path, limits: Limits) -> zipfile.ZipFile:
    """Open an OOXML container and refuse zip bombs before anything reads it."""
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise CorruptFile("The file looks like an Office document but its container is damaged.") from exc
    infos = zf.infolist()
    if len(infos) > limits.max_zip_entries:
        raise UnsafeFile(f"The document container has {len(infos)} parts (limit {limits.max_zip_entries}).")
    total = sum(i.file_size for i in infos)
    compressed = sum(i.compress_size for i in infos) or 1
    if total > limits.max_zip_uncompressed:
        raise UnsafeFile("The document would expand to more than the allowed size (possible zip bomb).")
    if total / compressed > limits.max_zip_ratio and total > 10 * 1024 * 1024:
        raise UnsafeFile("The document has an extreme compression ratio (possible zip bomb).")
    return zf


def _decode_head(raw: bytes) -> str | None:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\x00" in raw:
        return None
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _looks_delimited(text: str) -> bool:
    lines = [ln for ln in text.splitlines() if ln.strip()][:20]
    if len(lines) < 3:
        return False
    try:
        dialect = csv.Sniffer().sniff("\n".join(lines), delimiters=",;\t|")
    except csv.Error:
        return False
    counts = [len(r) for r in csv.reader(io.StringIO("\n".join(lines)), dialect)]
    if not counts or counts[0] < 2:
        return False
    return sum(c == counts[0] for c in counts) / len(counts) >= 0.8


def detect(path: Path, limits: Limits) -> Detection:
    size = path.stat().st_size
    if size == 0:
        raise EmptyFile("The file is empty (0 bytes).")
    if size > limits.max_file_bytes:
        raise FileTooLarge(
            f"The file is {size / 1_048_576:.1f} MB; the limit is {limits.max_file_bytes / 1_048_576:.0f} MB."
        )
    ext = path.suffix.lower()
    with path.open("rb") as f:
        head = f.read(65536)

    kind: str | None = None
    reason = ""
    macros = False

    if b"%PDF-" in head[:1024]:
        kind, reason = "pdf", "PDF header"
    elif head.startswith(b"SQLite format 3\x00"):
        kind, reason = "sqlite", "SQLite header"
    elif head[:2] == b"PK" and head[2:4] in (b"\x03\x04", b"\x05\x06"):
        zf = check_zip_safety(path, limits)
        names = set(zf.namelist())
        zf.close()
        if "xl/workbook.xml" in names:
            kind, reason = "xlsx", "Excel workbook container"
            macros = "xl/vbaProject.bin" in names
        elif "word/document.xml" in names:
            kind, reason = "docx", "Word document container"
        else:
            raise UnsupportedFileType("This is a ZIP-based file, but not an Excel or Word document.")
    elif head.startswith(_OLE2):
        found = _scan_for(path, [_ENCRYPTED, "Workbook".encode("utf-16le"), "WordDocument".encode("utf-16le")])
        if _ENCRYPTED in found:
            raise PasswordProtected("This Office file is password-protected. Remove the password and try again.")
        if "Workbook".encode("utf-16le") in found:
            kind, reason = "xls", "legacy Excel workbook (OLE2)"
        elif "WordDocument".encode("utf-16le") in found:
            raise UnsupportedFileType("Legacy .doc files are not supported. Save the file as .docx first.")
        else:
            raise UnsupportedFileType("This is an old Office container of an unsupported kind.")
    elif head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff") or head[:4] in (b"II*\x00", b"MM\x00*"):
        kind, reason = "image", "image header"
    elif head[:2] == b"MZ" or head.startswith(b"\x7fELF") or head.startswith((b"#!", b"\xca\xfe\xba\xbe")):
        raise UnsupportedFileType("Executable or script files are never imported.")
    else:
        text = _decode_head(head)
        if text is None:
            raise UnsupportedFileType("This looks like a binary file of an unsupported type.")
        stripped = text.lstrip()
        if stripped[:1] in ("{", "["):
            try:
                json.loads(path.read_text(encoding="utf-8-sig"))
                kind, reason = "json", "valid JSON"
            except (ValueError, UnicodeDecodeError):
                if ext == ".json":
                    raise CorruptFile("The file is named .json but is not valid JSON.")
        if kind is None:
            if ext == ".sql" or len(_SQL_LINE.findall(text)) >= 2:
                kind, reason = "sql", "SQL statements (inspected only, never executed)"
            elif ext == ".txt" or ext in {".log", ".text", ".md"}:
                kind, reason = "txt", "plain text"
            elif ext in {".csv", ".tsv"} or _looks_delimited(text):
                kind, reason = "csv", "delimited text"
            else:
                kind, reason = "txt", "plain text"

    det = Detection(kind=kind, reason=reason, has_macros=macros)
    if ext and ext not in ALLOWED_EXTENSIONS.get(kind, set()):
        det.warnings.append(
            ParseWarning(
                "EXTENSION_MISMATCH",
                f"The file is named *{ext} but its content is {kind.upper()}. It was handled as {kind.upper()}.",
            )
        )
    if macros:
        det.warnings.append(ParseWarning("MACROS_IGNORED", "The workbook contains macros. They are never run."))
    return det
