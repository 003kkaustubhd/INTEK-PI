"""Shared types for the importers: errors, warnings, tables and the parse result."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

Cell = str | int | float | bool | None


# --------------------------------------------------------------------------- errors
class ImportFailure(Exception):
    """A file that cannot be parsed. `code` is stable, `message` is safe to show to the user."""

    code = "import_failed"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class UnsupportedFileType(ImportFailure):
    code = "unsupported_type"


class FileTooLarge(ImportFailure):
    code = "file_too_large"


class EmptyFile(ImportFailure):
    code = "empty_file"


class CorruptFile(ImportFailure):
    code = "corrupt_file"


class PasswordProtected(ImportFailure):
    code = "password_protected"


class OcrUnavailable(ImportFailure):
    code = "ocr_unavailable"


class UnsafeFile(ImportFailure):
    code = "unsafe_file"


# --------------------------------------------------------------------------- results
@dataclass
class ParseWarning:
    code: str
    message: str
    location: str | None = None  # e.g. "sheet Q1 Data", "page 3"


@dataclass
class ParsedTable:
    name: str
    rows: list[list[Cell]]  # the RAW grid, nothing cleaned or interpreted (that is M3)
    row_count: int  # total rows in the source (rows may be capped in memory)
    column_count: int
    truncated: bool = False
    header_row_hint: int | None = None  # best guess only; M3 owns real header detection
    has_named_columns: bool = False  # True for databases/JSON where row 0 IS the column names
    notes: dict[str, Any] = field(default_factory=dict)  # e.g. merged ranges, sheet state


@dataclass
class ParseResult:
    kind: str
    tables: list[ParsedTable] = field(default_factory=list)
    text: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    warnings: list[ParseWarning] = field(default_factory=list)
    source_sha256: str = ""
    source_size: int = 0

    def warn(self, code: str, message: str, location: str | None = None) -> None:
        self.warnings.append(ParseWarning(code, message, location))


# --------------------------------------------------------------------------- helpers
_NUMERIC = re.compile(r"^[\s$€£¥+\-]*[\d.,]+\s*%?\s*$")


def to_cell(value: Any) -> Cell:
    """Make any parser value JSON-safe without interpreting it."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            return str(value)
        return value
    if isinstance(value, dt.datetime):
        return value.isoformat(timespec="seconds") if (value.hour or value.minute or value.second) else value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, dt.time):
        return value.isoformat(timespec="seconds")
    if isinstance(value, dt.timedelta):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return f"<binary {len(value)} bytes>"
    s = str(value)
    return None if s == "" else s


def column_letters(n: int) -> list[str]:
    out = []
    for i in range(n):
        s, k = "", i
        while True:
            s = chr(65 + k % 26) + s
            k = k // 26 - 1
            if k < 0:
                break
        out.append(s)
    return out


def guess_header_row(rows: list[list[Cell]]) -> int | None:
    """A hint for the UI: the first early row that looks like column labels."""
    if len(rows) < 2:
        return None
    width = max((sum(c is not None for c in r) for r in rows[:30]), default=0)
    if width < 2:
        return None
    for i, row in enumerate(rows[:10]):
        filled = [c for c in row if c is not None]
        if len(filled) < max(2, int(width * 0.8)):
            continue
        texty = sum(isinstance(c, str) and not _NUMERIC.match(c) for c in filled)
        if texty / len(filled) >= 0.6:
            return i
    return None
