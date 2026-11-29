"""Import API. Files are referenced where they are (never copied or moved) and hashed for dedupe."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.app_settings import log_activity, now_iso
from app.database.models import ImportedFile
from app.importers.base import ImportFailure, ParseResult
from app.importers.limits import Limits
from app.importers.service import parse_file, sha256_file

log = logging.getLogger("kpi.imports")
router = APIRouter()

PREVIEW_MAX_ROWS = 200


class ImportRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class TableSummary(BaseModel):
    name: str
    rows: int  # data rows (header excluded for databases/JSON)
    columns: int
    truncated: bool = False


class WarningOut(BaseModel):
    code: str
    message: str
    location: str | None = None


class ImportedFileOut(BaseModel):
    id: int
    display_name: str
    path: str
    kind: str | None
    size_bytes: int
    sha256: str
    status: str
    imported_at: str
    tables: list[TableSummary] = []
    warnings: list[WarningOut] = []
    error_code: str | None = None
    error_message: str | None = None
    duplicate: bool = False


class TablePreview(BaseModel):
    name: str
    rows: list[list[str | int | float | bool | None]]
    row_count: int
    column_count: int
    truncated: bool
    header_row_hint: int | None
    has_named_columns: bool


class PreviewOut(BaseModel):
    file: ImportedFileOut
    tables: list[TablePreview]
    text_excerpt: str
    text_length: int


def _summary(result: ParseResult) -> dict:
    return {
        "tables": [
            {"name": t.name, "rows": t.row_count - 1 if t.has_named_columns else t.row_count,
             "columns": t.column_count, "truncated": t.truncated}
            for t in result.tables
        ],
        "warnings": [{"code": w.code, "message": w.message, "location": w.location} for w in result.warnings],
    }


def _out(row: ImportedFile, *, duplicate: bool = False) -> ImportedFileOut:
    s = json.loads(row.summary)
    return ImportedFileOut(
        id=row.id, display_name=row.display_name, path=row.path, kind=row.kind,
        size_bytes=row.size_bytes, sha256=row.sha256, status=row.status, imported_at=row.imported_at,
        tables=s.get("tables", []), warnings=s.get("warnings", []),
        error_code=row.error_code, error_message=row.error_message, duplicate=duplicate,
    )


def _checked_path(raw: str) -> Path:
    p = Path(raw)
    if not p.is_absolute():
        raise HTTPException(400, "The path must be absolute.")
    try:
        p = p.resolve(strict=True)
    except OSError as exc:
        raise HTTPException(404, "The file was not found.") from exc
    if not p.is_file():
        raise HTTPException(400, "The path is not a regular file.")
    return p


@router.post("/imports", response_model=ImportedFileOut)
def import_file(body: ImportRequest, request: Request) -> ImportedFileOut:
    path = _checked_path(body.path)
    limits = Limits.from_env()
    size = path.stat().st_size
    digest = sha256_file(path)
    tmp_root = request.app.state.settings.data_dir / "tmp"

    with request.app.state.session_factory.begin() as session:
        existing = session.scalar(select(ImportedFile).where(ImportedFile.sha256 == digest))
        if existing is not None:
            return _out(existing, duplicate=True)

        row = ImportedFile(
            sha256=digest, path=str(path), display_name=path.name, kind=None, size_bytes=size,
            status="imported", imported_at=now_iso(), summary="{}",
        )
        try:
            result = parse_file(path, limits, tmp_root=tmp_root)
            row.kind = result.kind
            row.summary = json.dumps(_summary(result))
            # Kind, counts and warning codes only: no file names, cell values or personal data.
            log_activity(session, "import", f"Imported a {result.kind.upper()} file ({len(result.tables)} table(s))")
        except ImportFailure as exc:
            row.status = "rejected"
            row.error_code, row.error_message = exc.code, exc.message
            log_activity(session, "import", f"Rejected a file: {exc.code}")
        except Exception:  # a parser bug must not take the API down or hide the file
            log.exception("Unexpected importer error")
            row.status = "rejected"
            row.error_code, row.error_message = "internal_error", "The file could not be read because of an unexpected error."
            log_activity(session, "import", "Rejected a file: internal_error")
        session.add(row)
        session.flush()
        return _out(row)


@router.get("/imports", response_model=list[ImportedFileOut])
def list_imports(request: Request) -> list[ImportedFileOut]:
    with request.app.state.session_factory() as session:
        rows = session.scalars(select(ImportedFile).order_by(ImportedFile.id.desc()).limit(500)).all()
        return [_out(r) for r in rows]


@router.get("/imports/{import_id}/preview", response_model=PreviewOut)
def preview(import_id: int, request: Request, rows: int = 50) -> PreviewOut:
    rows = max(1, min(rows, PREVIEW_MAX_ROWS))
    with request.app.state.session_factory() as session:
        row = session.get(ImportedFile, import_id)
        if row is None:
            raise HTTPException(404, "Import not found.")
        if row.status != "imported":
            raise HTTPException(409, "This file was rejected and has nothing to preview.")
        out = _out(row)
        path = Path(row.path)
        digest = row.sha256
    if not path.is_file():
        raise HTTPException(410, "The original file is no longer at its location.")
    if sha256_file(path) != digest:
        raise HTTPException(409, "The file changed since it was imported. Import it again.")
    result = parse_file(path, tmp_root=request.app.state.settings.data_dir / "tmp")
    return PreviewOut(
        file=out,
        tables=[
            TablePreview(name=t.name, rows=t.rows[:rows], row_count=t.row_count, column_count=t.column_count,
                         truncated=t.truncated or len(t.rows) > rows, header_row_hint=t.header_row_hint,
                         has_named_columns=t.has_named_columns)
            for t in result.tables
        ],
        text_excerpt=result.text[:5000],
        text_length=len(result.text),
    )


@router.delete("/imports/{import_id}", status_code=204)
def delete_import(import_id: int, request: Request) -> None:
    """Forget an import. The original file is never touched."""
    with request.app.state.session_factory.begin() as session:
        row = session.get(ImportedFile, import_id)
        if row is None:
            raise HTTPException(404, "Import not found.")
        session.delete(row)
        log_activity(session, "import", "Removed an import record")


def count_imported(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(ImportedFile).where(ImportedFile.status == "imported")) or 0
