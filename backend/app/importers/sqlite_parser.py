"""SQLite files: opened read-only and immutable, with an authorizer that allows only SELECT reads.

Nothing stored in the file is executed: views, triggers and virtual tables are not run.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from app.importers.base import Cell, CorruptFile, ParseResult, to_cell
from app.importers.common import ParseContext, add_table, build_table

_ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}


def _authorizer(action: int, *_: object) -> int:
    return sqlite3.SQLITE_OK if action in _ALLOWED else sqlite3.SQLITE_DENY


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class SqliteParser:
    kind = "sqlite"

    def parse(self, path: Path, ctx: ParseContext) -> ParseResult:
        result = ParseResult(kind=self.kind)
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        try:
            con = sqlite3.connect(uri, uri=True, timeout=1)
        except sqlite3.Error as exc:
            raise CorruptFile("The SQLite file could not be opened.") from exc
        try:
            deadline = time.monotonic() + ctx.limits.sqlite_query_seconds
            # Called every 100k VM steps; a non-zero return aborts the running query.
            con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 100_000)
            try:
                entries = con.execute("SELECT type, name FROM sqlite_master ORDER BY rowid").fetchall()
            except sqlite3.DatabaseError as exc:
                raise CorruptFile("The file is not a readable SQLite database.") from exc
            con.set_authorizer(_authorizer)
            con.text_factory = lambda b: b.decode("utf-8", errors="replace")
            views = [n for t, n in entries if t == "view"]
            tables = [n for t, n in entries if t == "table" and not n.startswith("sqlite_")]
            if views:
                result.warn("VIEWS_NOT_READ", f"{len(views)} view(s) were not read (views are stored queries, never run): " + ", ".join(views[:10]))
            result.metadata["tables"] = tables
            for name in tables:
                deadline = time.monotonic() + ctx.limits.sqlite_query_seconds
                try:
                    cur = con.execute(f"SELECT * FROM {_quote(name)} LIMIT ?", (ctx.limits.max_rows_per_table,))
                    header: list[Cell] = [d[0] for d in cur.description]
                    rows = [header] + [[to_cell(v) for v in r] for r in cur.fetchall()]
                    total = con.execute(f"SELECT COUNT(*) FROM {_quote(name)}").fetchone()[0] + 1
                except sqlite3.Error as exc:
                    result.warn("TABLE_UNREADABLE", f"Table '{name}' could not be read: {type(exc).__name__}.", f"table {name}")
                    continue
                add_table(result, build_table(name, rows, ctx, result, total_rows=total, named_columns=True, location=f"table {name}"), ctx)
        finally:
            con.close()
        return result
