"""Parser interface and shared table-building helpers."""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.importers.base import Cell, ParsedTable, ParseResult, guess_header_row
from app.importers.detect import Detection
from app.importers.limits import Limits


@dataclass
class ParseContext:
    limits: Limits
    detection: Detection
    tmp_root: Path | None = None  # app-data temp area; falls back to the OS temp dir
    ocr_language: str = "eng"
    tesseract_cmd: str | None = None
    filename: str = ""  # used only for naming tables, never logged

    @contextmanager
    def temp_dir(self) -> Iterator[Path]:
        """Private temp directory that is always removed, even on errors."""
        if self.tmp_root:
            self.tmp_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="kpi-", dir=self.tmp_root) as d:
            yield Path(d)


class Parser(Protocol):
    kind: str

    def parse(self, path: Path, ctx: ParseContext) -> ParseResult: ...


def build_table(
    name: str,
    rows: list[list[Cell]],
    ctx: ParseContext,
    result: ParseResult,
    *,
    total_rows: int | None = None,
    named_columns: bool = False,
    location: str | None = None,
    notes: dict | None = None,
) -> ParsedTable:
    """Normalize a raw grid: rectangular, capped, cell size limited. Reports anything it changes."""
    lim = ctx.limits
    total = total_rows if total_rows is not None else len(rows)
    truncated = total > len(rows) or len(rows) > lim.max_rows_per_table
    if len(rows) > lim.max_rows_per_table:
        rows = rows[: lim.max_rows_per_table]
    if truncated:
        result.warn(
            "ROWS_TRUNCATED",
            f"Only the first {len(rows):,} of {total:,} rows are held in memory for this table. "
            "The full file is re-read when needed.",
            location,
        )
    width = max((len(r) for r in rows), default=0)
    ragged = sum(1 for r in rows if len(r) != width)
    out: list[list[Cell]] = []
    clipped = 0
    for r in rows:
        r = list(r) + [None] * (width - len(r))
        for i, c in enumerate(r):
            if isinstance(c, str) and len(c) > lim.max_cell_chars:
                r[i] = c[: lim.max_cell_chars]
                clipped += 1
        out.append(r)
    if ragged:
        result.warn(
            "RAGGED_ROWS",
            f"{ragged} row(s) had a different number of fields than the widest row; short rows were padded with empty cells.",
            location,
        )
    if clipped:
        result.warn("CELLS_CLIPPED", f"{clipped} cell(s) were longer than {lim.max_cell_chars:,} characters and were clipped.", location)
    return ParsedTable(
        name=name,
        rows=out,
        row_count=total,
        column_count=width,
        truncated=truncated,
        header_row_hint=0 if named_columns else guess_header_row(out),
        has_named_columns=named_columns,
        notes=notes or {},
    )


def add_table(result: ParseResult, table: ParsedTable, ctx: ParseContext) -> bool:
    if len(result.tables) >= ctx.limits.max_tables:
        result.warn("TABLES_LIMIT", f"Only the first {ctx.limits.max_tables} tables are kept.")
        return False
    result.tables.append(table)
    return True


def clip_text(text: str, ctx: ParseContext, result: ParseResult) -> str:
    if len(text) > ctx.limits.max_text_chars:
        result.warn("TEXT_TRUNCATED", f"Text was cut at {ctx.limits.max_text_chars:,} characters.")
        return text[: ctx.limits.max_text_chars]
    return text
