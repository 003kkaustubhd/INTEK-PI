"""Every sample file must parse to exactly what resources/sample_data/expected.json says."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.importers.base import (
    CorruptFile, EmptyFile, FileTooLarge, OcrUnavailable, UnsafeFile, UnsupportedFileType,
)
from app.importers.limits import Limits
from app.importers.ocr import find_tesseract
from app.importers.common import ParseContext
from app.importers.detect import Detection
from app.importers.service import parse_file

SAMPLES = Path(__file__).resolve().parents[2] / "resources" / "sample_data"
EXPECTED = json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))["files"]
HAVE_OCR = find_tesseract(ParseContext(Limits(), Detection("x", ""))) is not None
NEEDS_OCR = {"kpi_scanned.pdf", "scanned_note.png"}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_sample_matches_expected(name: str) -> None:
    exp = EXPECTED[name]
    if name in NEEDS_OCR and not HAVE_OCR:
        pytest.skip("Tesseract is not installed")
    res = parse_file(SAMPLES / name)
    assert res.kind == exp["kind"]
    got = []
    for t in res.tables:
        # Named-column tables (databases, JSON) hold the header as row 0; expected counts data rows.
        rows = t.row_count - 1 if t.has_named_columns else t.row_count
        got.append({"name": t.name, "rows": rows, "columns": t.column_count})
    assert got == exp["tables"]
    assert sorted({w.code for w in res.warnings}) == exp["warnings"]
    for needle in exp["text_contains"]:
        assert needle in res.text
    assert len(res.source_sha256) == 64


def test_scanned_without_ocr_is_reported_not_silent() -> None:
    if HAVE_OCR:
        pytest.skip("Tesseract is installed")
    res = parse_file(SAMPLES / "kpi_scanned.pdf")
    assert "SCANNED_PAGES_SKIPPED" in {w.code for w in res.warnings}
    with pytest.raises(OcrUnavailable):
        parse_file(SAMPLES / "scanned_note.png")


def test_sql_is_never_executed(tmp_path: Path) -> None:
    f = tmp_path / "evil.sql"
    f.write_text("CREATE TABLE t (a TEXT);\nINSERT INTO t VALUES ('x');\nDROP TABLE t;\n"
                 "ATTACH DATABASE 'pwned.db' AS p;\n", encoding="utf-8")
    res = parse_file(f)
    assert not (tmp_path / "pwned.db").exists()
    codes = {w.code for w in res.warnings}
    assert "DESTRUCTIVE_SQL" in codes
    assert res.tables[0].row_count == 2  # header + 1 row; the DROP did not "remove" anything


def test_sqlite_is_not_modified(tmp_path: Path) -> None:
    import shutil

    copy = tmp_path / "x.sqlite"
    shutil.copy(SAMPLES / "hr_export.sqlite", copy)
    before = copy.read_bytes()
    parse_file(copy)
    assert copy.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["x.sqlite"]  # no -wal/-shm/-journal


def test_executables_and_empty_and_oversize_are_refused(tmp_path: Path) -> None:
    exe = tmp_path / "a.csv"
    exe.write_bytes(b"MZ\x90\x00" + b"\x00" * 100)
    with pytest.raises(UnsupportedFileType):
        parse_file(exe)
    empty = tmp_path / "e.csv"
    empty.write_bytes(b"")
    with pytest.raises(EmptyFile):
        parse_file(empty)
    with pytest.raises(FileTooLarge):
        parse_file(SAMPLES / "kpi_q1_emp_id.csv", Limits(max_file_bytes=10))


def test_type_comes_from_content_not_extension(tmp_path: Path) -> None:
    f = tmp_path / "data.txt"
    f.write_bytes((SAMPLES / "kpi_report_multisheet.xlsx").read_bytes())
    res = parse_file(f)
    assert res.kind == "xlsx"
    assert "EXTENSION_MISMATCH" in {w.code for w in res.warnings}


def test_corrupt_files_fail_cleanly(tmp_path: Path) -> None:
    f = tmp_path / "broken.xlsx"
    f.write_bytes(b"PK\x03\x04" + b"garbage" * 50)
    with pytest.raises((CorruptFile, UnsafeFile, UnsupportedFileType)):
        parse_file(f)
    pdf = tmp_path / "broken.pdf"
    pdf.write_bytes(b"%PDF-1.4\nnot really")
    with pytest.raises(CorruptFile):
        parse_file(pdf)


def test_rows_cap_is_reported(tmp_path: Path) -> None:
    f = tmp_path / "big.csv"
    f.write_text("a,b\n" + "\n".join(f"{i},{i}" for i in range(50)) + "\n", encoding="utf-8")
    res = parse_file(f, Limits(max_rows_per_table=10))
    assert res.tables[0].truncated and res.tables[0].row_count == 51
    assert "ROWS_TRUNCATED" in {w.code for w in res.warnings}
