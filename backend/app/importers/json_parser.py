from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.importers.base import Cell, CorruptFile, ParseResult, UnsafeFile
from app.importers.common import ParseContext, add_table, build_table
from app.importers.textio import read_text


def _depth(o: Any, limit: int, d: int = 0) -> int:
    if d > limit:
        return d
    if isinstance(o, dict):
        return max((_depth(v, limit, d + 1) for v in o.values()), default=d)
    if isinstance(o, list):
        return max((_depth(v, limit, d + 1) for v in o), default=d)
    return d


def _flatten(prefix: str, value: Any, out: dict[str, Cell], depth: int = 0) -> None:
    """Nested objects become dotted columns; lists stay as compact JSON text (nothing is dropped)."""
    if isinstance(value, dict) and depth < 4 and value:
        for k, v in value.items():
            _flatten(f"{prefix}.{k}" if prefix else str(k), v, out, depth + 1)
    elif isinstance(value, (dict, list)):
        out[prefix] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    elif isinstance(value, (str, int, float, bool)) or value is None:
        out[prefix] = None if value == "" else value
    else:
        out[prefix] = str(value)


def _records_to_rows(records: list[Any]) -> tuple[list[list[Cell]], int]:
    flats: list[dict[str, Cell]] = []
    scalars = 0
    for rec in records:
        if isinstance(rec, dict):
            f: dict[str, Cell] = {}
            _flatten("", rec, f)
            flats.append(f)
        else:
            scalars += 1
            flats.append({"value": rec if isinstance(rec, (str, int, float, bool)) or rec is None else json.dumps(rec)})
    cols: list[str] = []
    seen: set[str] = set()
    for f in flats:
        for k in f:
            if k not in seen:
                seen.add(k)
                cols.append(k)
    rows: list[list[Cell]] = [list(cols)] + [[f.get(c) for c in cols] for f in flats]
    return rows, scalars


class JsonParser:
    kind = "json"

    def parse(self, path: Path, ctx: ParseContext) -> ParseResult:
        result = ParseResult(kind=self.kind)
        text = read_text(path, result)
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise CorruptFile(f"The file is not valid JSON: {exc}") from exc
        except RecursionError as exc:
            raise UnsafeFile("The JSON is nested too deeply.") from exc
        if _depth(data, ctx.limits.max_json_depth) > ctx.limits.max_json_depth:
            raise UnsafeFile(f"The JSON is nested deeper than {ctx.limits.max_json_depth} levels.")

        used = False
        if isinstance(data, list) and data and all(isinstance(x, dict) for x in data):
            rows, _ = _records_to_rows(data)
            add_table(result, build_table("$", rows, ctx, result, named_columns=True), ctx)
            used = True
        elif isinstance(data, dict):
            leftovers: dict[str, Any] = {}
            for key, val in data.items():
                if isinstance(val, list) and val and all(isinstance(x, dict) for x in val):
                    rows, _ = _records_to_rows(val)
                    add_table(result, build_table(str(key), rows, ctx, result, named_columns=True), ctx)
                    used = True
                else:
                    leftovers[key] = val
            if used and leftovers:
                # Nothing is dropped: each small object becomes its own one-row table and the
                # remaining scalars are kept together in "other_fields".
                rest: dict[str, Any] = {}
                for key, val in leftovers.items():
                    if isinstance(val, dict) and val:
                        flat: dict[str, Cell] = {}
                        _flatten("", val, flat)
                        add_table(result, build_table(str(key), [list(flat), list(flat.values())], ctx, result, named_columns=True), ctx)
                    else:
                        rest[key] = val
                if rest:
                    flat = {}
                    _flatten("", rest, flat)
                    add_table(result, build_table("other_fields", [list(flat), list(flat.values())], ctx, result, named_columns=True), ctx)
            elif not used:
                flat = {}
                _flatten("", data, flat)
                add_table(result, build_table("$", [list(flat), list(flat.values())], ctx, result, named_columns=True), ctx)
                used = True
        if not used:
            result.warn("NOT_TABULAR", "The JSON is not a list of records or an object; it is kept as text only.")
        result.text = json.dumps(data, indent=2, ensure_ascii=False)[: ctx.limits.max_text_chars]
        result.metadata["top_level"] = type(data).__name__
        return result

