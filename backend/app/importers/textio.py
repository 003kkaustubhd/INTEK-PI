"""Text decoding shared by the CSV, TXT, JSON and SQL parsers."""

from __future__ import annotations

from pathlib import Path

from app.importers.base import ParseResult


def read_text(path: Path, result: ParseResult, location: str | None = None) -> str:
    """Decode a text file. Tries UTF-8 (with BOM), UTF-16 (with BOM), then Windows-1252.

    A fallback is reported as a warning, never silent. Undecodable bytes are counted, not hidden.
    """
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    text = raw.decode("cp1252", errors="replace")
    bad = text.count("\ufffd")
    result.warn("ENCODING_FALLBACK", "The file is not valid UTF-8; it was read as Windows-1252.", location)
    if bad:
        result.warn("UNDECODABLE_BYTES", f"{bad} byte(s) could not be decoded and were replaced with U+FFFD.", location)
    return text
