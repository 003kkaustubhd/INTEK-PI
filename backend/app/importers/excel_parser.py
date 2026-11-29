"""XLSX/XLSM and legacy XLS via python-calamine (read-only, never evaluates macros or formulas).

Hidden sheets and merged cells are found by scanning the workbook XML as text; no XML parser
runs on untrusted input.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from app.importers.base import Cell, CorruptFile, ParseResult, to_cell
from app.importers.common import ParseContext, add_table, build_table
from app.importers.detect import check_zip_safety

_SHEET_TAG = re.compile(rb"<(?:\w+:)?sheet\b[^>]*>")
_ATTR = re.compile(rb'(\w+(?::\w+)?)="([^"]*)"')
_REL = re.compile(rb"<Relationship\b[^>]*>")
_MERGE = re.compile(rb"<(?:\w+:)?mergeCell\b")


def _attrs(tag: bytes) -> dict[str, str]:
    return {k.decode(): v.decode("utf-8", "replace") for k, v in _ATTR.findall(tag)}


def _sheet_facts(path: Path, ctx: ParseContext) -> dict[str, dict]:
    """name -> {"state": ..., "merges": n} for XLSX; empty if it cannot be determined."""
    facts: dict[str, dict] = {}
    try:
        with check_zip_safety(path, ctx.limits) as zf:
            wb = zf.read("xl/workbook.xml")
            rels = {}
            for tag in _REL.findall(zf.read("xl/_rels/workbook.xml.rels")):
                a = _attrs(tag)
                rels[a.get("Id", "")] = a.get("Target", "")
            for tag in _SHEET_TAG.findall(wb):
                a = _attrs(tag)
                name = a.get("name", "")
                target = rels.get(a.get("r:id", ""), "").lstrip("/")
                part = target if target.startswith("xl/") else f"xl/{target}"
                merges = 0
                if part in zf.namelist():
                    info = zf.getinfo(part)
                    if info.file_size <= 200 * 1024 * 1024:
                        merges = len(_MERGE.findall(zf.read(part)))
                facts[name] = {"state": a.get("state", "visible"), "merges": merges}
    except (KeyError, zipfile.BadZipFile):
        return facts
    return facts


class _CalamineParser:
    kind = "xlsx"

    def parse(self, path: Path, ctx: ParseContext) -> ParseResult:
        from python_calamine import CalamineWorkbook

        result = ParseResult(kind=self.kind)
        try:
            book = CalamineWorkbook.from_path(str(path))
        except Exception as exc:  # calamine raises generic exceptions for damaged files
            raise CorruptFile("The workbook could not be opened; it may be damaged.") from exc
        facts = _sheet_facts(path, ctx) if self.kind == "xlsx" else {}
        result.metadata["sheets"] = list(book.sheet_names)
        for name in book.sheet_names:
            info = facts.get(name, {})
            if info.get("state", "visible") != "visible":
                result.warn("HIDDEN_SHEET", f"Sheet '{name}' is hidden; it was still read.", f"sheet {name}")
            if info.get("merges"):
                result.warn(
                    "MERGED_CELLS",
                    f"Sheet '{name}' has {info['merges']} merged range(s). Only the top-left cell of a "
                    "merged range holds a value; the rest are empty.",
                    f"sheet {name}",
                )
            try:
                grid = book.get_sheet_by_name(name).to_python(skip_empty_area=False)
            except Exception as exc:
                result.warn("SHEET_UNREADABLE", f"Sheet '{name}' could not be read: {type(exc).__name__}.", f"sheet {name}")
                continue
            total = len(grid)
            rows: list[list[Cell]] = [[to_cell(c) for c in r] for r in grid[: ctx.limits.max_rows_per_table]]
            # Trailing fully empty rows are layout noise, but are counted in a note, not hidden.
            while rows and all(c is None for c in rows[-1]):
                rows.pop()
                total -= 1
            if not rows:
                result.warn("EMPTY_SHEET", f"Sheet '{name}' has no data.", f"sheet {name}")
                continue
            add_table(
                result,
                build_table(name, rows, ctx, result, total_rows=total, location=f"sheet {name}",
                            notes={"state": info.get("state", "visible"), "merged_ranges": info.get("merges", 0)}),
                ctx,
            )
        return result


class XlsxParser(_CalamineParser):
    kind = "xlsx"


class XlsParser(_CalamineParser):
    kind = "xls"
