from __future__ import annotations

import csv
import io
from pathlib import Path

from app.importers.base import Cell, CorruptFile, ParseResult
from app.importers.common import ParseContext, add_table, build_table
from app.importers.textio import read_text


class CsvParser:
    kind = "csv"

    def parse(self, path: Path, ctx: ParseContext) -> ParseResult:
        result = ParseResult(kind=self.kind)
        text = read_text(path, result)
        csv.field_size_limit(50_000_000)
        sample = text[:65536]
        delimiter = ","
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
        except csv.Error:
            if path.suffix.lower() == ".tsv":
                delimiter = "\t"
            else:
                result.warn("DELIMITER_GUESSED", "The delimiter could not be detected; a comma was assumed.")
        result.metadata["delimiter"] = {"\t": "TAB"}.get(delimiter, delimiter)

        rows: list[list[Cell]] = []
        total = 0
        cap = ctx.limits.max_rows_per_table
        try:
            for record in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
                total += 1
                if len(rows) < cap:
                    rows.append([None if f == "" else f for f in record])
                if total >= ctx.limits.max_count_rows:
                    result.warn("COUNT_STOPPED", f"Stopped counting rows at {total:,}.")
                    break
        except csv.Error as exc:
            raise CorruptFile(f"The CSV could not be read: {exc}") from exc
        # A completely blank line is returned as [] by csv.reader; keep it visible as an empty row.
        name = Path(ctx.filename or path.name).stem
        add_table(result, build_table(name, rows, ctx, result, total_rows=total), ctx)
        result.metadata["rows"] = total
        return result
