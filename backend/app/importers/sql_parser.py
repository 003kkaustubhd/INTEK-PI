"""SQL dumps: statements are tokenised and INSPECTED ONLY. Nothing is ever executed.

CREATE TABLE gives column names; INSERT ... VALUES gives rows. Destructive statements
(DROP/DELETE/UPDATE/ALTER/TRUNCATE) and PRAGMA are reported as warnings and ignored.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.importers.base import Cell, ParseResult
from app.importers.common import ParseContext, add_table, build_table
from app.importers.textio import read_text

_TOKEN = re.compile(r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]|--[^\n]*|/\*.*?\*/|;|[^'"`\[;/\-]+|.""", re.S)
_VALUE_TOKEN = re.compile(r"""\s*(?:('(?:[^']|'')*')|(\()|(\))|(,)|([^\s,()']+))""", re.S)
_CREATE = re.compile(r"""^\s*create\s+(?:temp(?:orary)?\s+)?table\s+(?:if\s+not\s+exists\s+)?([^\s(]+)\s*\((.*)\)\s*[^)]*$""", re.I | re.S)
_INSERT = re.compile(r"""^\s*insert\s+(?:or\s+\w+\s+)?into\s+([^\s(]+)\s*(\((?:[^()]*)\))?\s*values\s*(.*)$""", re.I | re.S)
_DESTRUCTIVE = re.compile(r"^\s*(drop|delete|update|alter|truncate|replace|attach|detach|vacuum|reindex)\b", re.I)
_CONSTRAINT = re.compile(r"^(primary|foreign|unique|check|constraint|key|index)\b", re.I)


def _ident(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] in "\"`[" and s[-1] in "\"`]":
        s = s[1:-1]
    return s.split(".")[-1].strip('"`[] ')


def _split_top(s: str, sep: str = ",") -> list[str]:
    """Split on a separator that is outside quotes and parentheses."""
    parts, depth, cur, quote = [], 0, [], ""
    for ch in s:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in "'\"`":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    if cur:
        parts.append("".join(cur))
    return parts

def _scalar(raw: str) -> Cell:
    if raw[0] == "'":
        return raw[1:-1].replace("''", "'") or None
    if raw.upper() == "NULL":
        return None
    try:
        return int(raw)
    except ValueError:
        try:
            return float(raw)
        except ValueError:
            return raw


def _tuples(text: str, limit: int) -> tuple[list[list[Cell]], bool]:
    """Parse "(a,b),(c,d)" into rows. Nested expressions are kept as raw text."""
    rows: list[list[Cell]] = []
    depth, row, cell = 0, [], []
    capped = False
    pos = 0

    def flush() -> None:
        row.append(_scalar(cell[0]) if len(cell) == 1 else ("".join(cell) or None))
        cell.clear()

    while pos < len(text):
        m = _VALUE_TOKEN.match(text, pos)
        if not m:
            break
        pos = m.end()
        s, open_, close, comma, other = m.groups()
        if open_:
            depth += 1
            if depth == 1:
                row = []
                cell.clear()
            else:
                cell.append("(")
        elif close:
            depth -= 1
            if depth == 0:
                flush()
                if len(rows) < limit:
                    rows.append(row)
                else:
                    capped = True
            elif depth > 0:
                cell.append(")")
        elif comma:
            if depth == 1:
                flush()
            elif depth > 1:
                cell.append(",")
        elif depth >= 1:
            cell.append(s or other)
    return rows, capped

class SqlParser:
    kind = "sql"

    def parse(self, path: Path, ctx: ParseContext) -> ParseResult:
        result = ParseResult(kind=self.kind)
        text = read_text(path, result)
        statements: list[str] = []
        cur: list[str] = []
        for tok in _TOKEN.findall(text):
            if tok == ";":
                stmt = "".join(cur).strip()
                if stmt:
                    statements.append(stmt)
                cur = []
                if len(statements) >= ctx.limits.sql_max_statements:
                    result.warn("STATEMENTS_LIMIT", f"Stopped after {len(statements):,} statements.")
                    break
            elif tok.startswith("--") or tok.startswith("/*"):
                continue  # comments are ignored
            else:
                cur.append(tok)
        tail = "".join(cur).strip()
        if tail:
            statements.append(tail)
            result.warn("UNTERMINATED_SQL", "The last statement has no closing semicolon.")

        columns: dict[str, list[str]] = {}
        data: dict[str, list[list[Cell]]] = {}
        capped: set[str] = set()
        counts: dict[str, int] = {}
        destructive = pragma = ignored = 0
        for stmt in statements:
            head = stmt.lstrip()[:12].lower()
            if head.startswith("pragma"):
                pragma += 1
            elif _DESTRUCTIVE.match(stmt):
                destructive += 1
            elif m := _CREATE.match(stmt):
                cols = []
                for part in _split_top(m.group(2)):
                    part = part.strip()
                    if part and not _CONSTRAINT.match(part):
                        cols.append(_ident(part.split()[0]))
                columns[_ident(m.group(1))] = cols
            elif m := _INSERT.match(stmt):
                name = _ident(m.group(1))
                if m.group(2):
                    columns[name] = [_ident(c) for c in _split_top(m.group(2)[1:-1])]
                rows, was_capped = _tuples(m.group(3), ctx.limits.max_rows_per_table - len(data.get(name, [])))
                data.setdefault(name, []).extend(rows)
                counts[name] = counts.get(name, 0) + len(rows)
                if was_capped:
                    capped.add(name)
            elif head.startswith(("begin", "commit", "end", "create index", "create unique", "rollback", "savepoint", "release")):
                pass
            else:
                ignored += 1
        if destructive:
            result.warn("DESTRUCTIVE_SQL", f"{destructive} destructive statement(s) (DROP/DELETE/UPDATE/ALTER...) were found and ignored. Nothing was executed.")
        if pragma:
            result.warn("PRAGMA_SQL", f"{pragma} PRAGMA statement(s) were found and ignored. Nothing was executed.")
        if ignored:
            result.warn("STATEMENTS_IGNORED", f"{ignored} other statement(s) were not understood and ignored. Nothing was executed.")
        for name in list(columns) + [n for n in data if n not in columns]:
            if name not in data and name not in columns:
                continue
            rows = data.get(name, [])
            header = columns.get(name) or [f"col{i + 1}" for i in range(max((len(r) for r in rows), default=0))]
            if name not in columns:
                result.warn("COLUMNS_UNKNOWN", f"No CREATE TABLE for '{name}'; columns were numbered.", f"table {name}")
            grid: list[list[Cell]] = [list(header)] + rows
            add_table(result, build_table(name, grid, ctx, result, named_columns=True, location=f"table {name}"), ctx)
        result.metadata["statements"] = len(statements)
        return result

