"""DOCX via python-docx: body text plus every table. Macros/fields are never executed."""

from __future__ import annotations

from pathlib import Path

from app.importers.base import Cell, CorruptFile, ParseResult
from app.importers.common import ParseContext, add_table, build_table, clip_text
from app.importers.detect import check_zip_safety


class DocxParser:
    kind = "docx"

    def parse(self, path: Path, ctx: ParseContext) -> ParseResult:
        from docx import Document

        check_zip_safety(path, ctx.limits).close()
        result = ParseResult(kind=self.kind)
        try:
            doc = Document(str(path))
        except Exception as exc:
            raise CorruptFile("The Word document could not be opened; it may be damaged.") from exc

        result.text = clip_text("\n".join(p.text for p in doc.paragraphs if p.text.strip()), ctx, result)
        for i, table in enumerate(doc.tables, start=1):
            rows: list[list[Cell]] = []
            merged = 0
            for row in table.rows:
                seen: set[int] = set()
                cells: list[Cell] = []
                for cell in row.cells:
                    key = id(cell._tc)
                    if key in seen:  # horizontally merged: the same cell is returned repeatedly
                        merged += 1
                        cells.append(None)
                        continue
                    seen.add(key)
                    text = cell.text.strip()
                    cells.append(text or None)
                rows.append(cells)
            if merged:
                result.warn(
                    "MERGED_CELLS",
                    f"Table {i} has merged cells; only the first cell of each merged span holds the text.",
                    f"table {i}",
                )
            add_table(result, build_table(f"Table {i}", rows, ctx, result, location=f"table {i}"), ctx)
        result.metadata["paragraphs"] = len(doc.paragraphs)
        result.metadata["tables"] = len(doc.tables)
        return result
