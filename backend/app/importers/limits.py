"""Resource limits for ingestion. Every limit fails loudly, never silently."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    max_file_bytes: int = 100 * 1024 * 1024
    max_rows_per_table: int = 200_000  # rows kept in memory per table; the true count is still reported
    max_count_rows: int = 5_000_000  # stop counting beyond this
    max_tables: int = 200
    max_text_chars: int = 2_000_000
    max_cell_chars: int = 32_767  # Excel's own cell limit
    max_pdf_pages: int = 500
    max_ocr_pages: int = 30
    ocr_seconds_per_page: int = 90
    max_zip_entries: int = 10_000
    max_zip_uncompressed: int = 1024 * 1024 * 1024
    max_zip_ratio: int = 200  # zip-bomb guard (uncompressed / compressed)
    max_json_depth: int = 64
    max_image_pixels: int = 100_000_000
    sqlite_query_seconds: int = 20
    sql_max_statements: int = 2_000_000

    @classmethod
    def from_env(cls) -> "Limits":
        mb = os.environ.get("KPI_MAX_FILE_MB")
        if mb and mb.isdigit() and int(mb) > 0:
            return cls(max_file_bytes=int(mb) * 1024 * 1024)
        return cls()
