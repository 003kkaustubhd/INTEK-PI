from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from app.importers.base import Cell, ParseResult
from app.importers.common import ParseContext, add_table, build_table, clip_text
from app.importers.textio import read_text


def _delimited_rows(text: str) -> list[list[Cell]] | None:
    """Only if the whole text is consistently delimited (>=3 lines, >=2 columns)."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 3:
        return None
    try:
        dialect = csv.Sniffer().sniff("\n".join(lines[:50]), delimiters=",;\t|")
    except csv.Error:
        return None
    rows = list(csv.reader(io.StringIO("\n".join(lines)), dialect))
    counts = [len(r) for r in rows]
    if counts[0] < 2 or sum(c == counts[0] for c in counts) / len(counts) < 0.9:
        return None
    return [[None if f == "" else f for f in r] for r in rows]


class TxtParser:
    kind = "txt"

    def parse(self, path: Path, ctx: ParseContext) -> ParseResult:
        result = ParseResult(kind=self.kind)
        text = read_text(path, result)
        result.text = clip_text(text, ctx, result)
        result.metadata["lines"] = text.count("\n") + (0 if text.endswith("\n") or not text else 1)
        rows = _delimited_rows(text)
        if rows:
            result.warn("TABLE_INFERRED", "The text is consistently delimited, so it was also read as a table.")
            add_table(result, build_table("Table 1", rows, ctx, result), ctx)
        return result


_WS = re.compile(r"\s+")


def normalize_ws(s: str) -> str:
    return _WS.sub(" ", s).strip()
