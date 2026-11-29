"""Entry point for ingestion: detect by content, hash, dispatch to the right parser."""

from __future__ import annotations

import hashlib
from pathlib import Path

from app.importers.base import ParseResult, UnsupportedFileType
from app.importers.common import ParseContext, Parser
from app.importers.csv_parser import CsvParser
from app.importers.detect import detect
from app.importers.docx_parser import DocxParser
from app.importers.excel_parser import XlsParser, XlsxParser
from app.importers.image_parser import ImageParser
from app.importers.json_parser import JsonParser
from app.importers.limits import Limits
from app.importers.pdf_parser import PdfParser
from app.importers.sql_parser import SqlParser
from app.importers.sqlite_parser import SqliteParser
from app.importers.txt_parser import TxtParser

PARSERS: dict[str, Parser] = {
    p.kind: p
    for p in (
        CsvParser(), XlsxParser(), XlsParser(), DocxParser(), PdfParser(),
        SqliteParser(), SqlParser(), JsonParser(), TxtParser(), ImageParser(),
    )
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def parse_file(
    path: Path,
    limits: Limits | None = None,
    *,
    tmp_root: Path | None = None,
    tesseract_cmd: str | None = None,
    display_name: str | None = None,
) -> ParseResult:
    """Parse one file. Raises an ImportFailure subclass for files that cannot be imported."""
    limits = limits or Limits.from_env()
    detection = detect(path, limits)
    parser = PARSERS.get(detection.kind)
    if parser is None:
        raise UnsupportedFileType(f"No importer for {detection.kind}.")
    ctx = ParseContext(limits=limits, detection=detection, tmp_root=tmp_root,
                       tesseract_cmd=tesseract_cmd, filename=display_name or path.name)
    result = parser.parse(path, ctx)
    result.warnings[:0] = detection.warnings
    result.metadata["detected_as"] = detection.reason
    result.source_size = path.stat().st_size
    result.source_sha256 = sha256_file(path)
    return result
