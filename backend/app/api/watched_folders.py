"""Watched Folders API (M6A): folder management, manual rescan, detection history, ignore/unignore, and manual Process."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app.core.app_settings import log_activity, now_iso
from app.database.models import WatchedFile, WatchedFolder
from app.importers.watcher import (
    DEFAULT_EXCLUDE_PATTERNS,
    DEFAULT_INCLUDE_EXTENSIONS,
    ingest,
    normalize_extensions,
)

router = APIRouter()


class WatchedFolderCreate(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    label: str | None = Field(default=None, max_length=120)
    recursive: bool = True
    enabled: bool = True
    include_extensions: list[str] = Field(default_factory=lambda: list(DEFAULT_INCLUDE_EXTENSIONS))
    include_patterns: list[str] = Field(default_factory=list)
    exclude_patterns: list[str] = Field(default_factory=lambda: list(DEFAULT_EXCLUDE_PATTERNS))
    copy_to_storage: bool = False
    watch_new_only: bool = False


class WatchedFolderUpdate(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    recursive: bool | None = None
    enabled: bool | None = None
    include_extensions: list[str] | None = None
    include_patterns: list[str] | None = None
    exclude_patterns: list[str] | None = None
    copy_to_storage: bool | None = None


class WatchedFolderOut(BaseModel):
    id: int
    path: str
    label: str
    recursive: bool
    enabled: bool
    include_extensions: list[str]
    include_patterns: list[str]
    exclude_patterns: list[str]
    copy_to_storage: bool
    ignore_existing_before: str | None = None
    status: str
    last_error: str | None
    last_scanned_at: str | None
    created_at: str
    updated_at: str
    total_files: int = 0
    pending_files: int = 0
    processed_files: int = 0


class WatchedFileOut(BaseModel):
    id: int
    folder_id: int
    path: str
    stored_path: str | None
    display_name: str
    size_bytes: int
    mtime_ns: int
    sha256: str | None
    previous_sha256: str | None
    status: str
    ignored: bool
    import_id: int | None
    error_code: str | None
    error_message: str | None
    first_seen_at: str
    last_seen_at: str
    processed_at: str | None


class IgnoreRequest(BaseModel):
    ignored: bool


class ProcessResultOut(BaseModel):
    file: WatchedFileOut
    import_id: int | None
    status: str


def _folder_out(f: WatchedFolder, files: list[WatchedFile]) -> WatchedFolderOut:
    pending = sum(1 for x in files if x.status in ("new", "updated", "locked"))
    processed = sum(1 for x in files if x.status in ("processed", "duplicate", "needs_review"))
    return WatchedFolderOut(
        id=f.id,
        path=f.path,
        label=f.label,
        recursive=bool(f.recursive),
        enabled=bool(f.enabled),
        include_extensions=json.loads(f.include_extensions_json),
        include_patterns=json.loads(f.include_patterns_json),
        exclude_patterns=json.loads(f.exclude_patterns_json),
        copy_to_storage=bool(f.copy_to_storage),
        ignore_existing_before=f.ignore_existing_before,
        status=f.status,
        last_error=f.last_error,
        last_scanned_at=f.last_scanned_at,
        created_at=f.created_at,
        updated_at=f.updated_at,
        total_files=len(files),
        pending_files=pending,
        processed_files=processed,
    )


def _file_out(r: WatchedFile) -> WatchedFileOut:
    return WatchedFileOut(
        id=r.id,
        folder_id=r.folder_id,
        path=r.path,
        stored_path=r.stored_path,
        display_name=r.display_name,
        size_bytes=r.size_bytes,
        mtime_ns=r.mtime_ns,
        sha256=r.sha256,
        previous_sha256=r.previous_sha256,
        status=r.status,
        ignored=bool(r.ignored),
        import_id=r.import_id,
        error_code=r.error_code,
        error_message=r.error_message,
        first_seen_at=r.first_seen_at,
        last_seen_at=r.last_seen_at,
        processed_at=r.processed_at,
    )


def _checked_dir(raw: str) -> Path:
    p = Path(raw.strip().strip('"'))
    if not p.is_absolute():
        raise HTTPException(400, "The folder path must be absolute.")
    try:
        resolved = p.resolve(strict=True)
    except OSError as exc:
        raise HTTPException(404, "The folder was not found.") from exc
    if not resolved.is_dir():
        raise HTTPException(400, "The path is not a directory.")
    return resolved


@router.get("/watched-folders", response_model=list[WatchedFolderOut])
def list_watched_folders(request: Request) -> list[WatchedFolderOut]:
    with request.app.state.session_factory() as session:
        folders = session.scalars(select(WatchedFolder).order_by(WatchedFolder.id)).all()
        all_files = session.scalars(select(WatchedFile)).all()
        by_folder: dict[int, list[WatchedFile]] = {}
        for wf in all_files:
            by_folder.setdefault(wf.folder_id, []).append(wf)
        return [_folder_out(f, by_folder.get(f.id, [])) for f in folders]


@router.post("/watched-folders", response_model=WatchedFolderOut)
def create_watched_folder(body: WatchedFolderCreate, request: Request) -> WatchedFolderOut:
    resolved = _checked_dir(body.path)
    pstr = str(resolved)
    ts = now_iso()

    with request.app.state.session_factory.begin() as session:
        existing = session.scalar(select(WatchedFolder).where(WatchedFolder.path == pstr))
        if existing is not None:
            raise HTTPException(409, "This folder is already being watched.")
        row = WatchedFolder(
            path=pstr,
            label=(body.label or resolved.name or pstr).strip(),
            recursive=1 if body.recursive else 0,
            enabled=1 if body.enabled else 0,
            include_extensions_json=json.dumps(normalize_extensions(body.include_extensions)),
            include_patterns_json=json.dumps([p.strip() for p in body.include_patterns if p.strip()]),
            exclude_patterns_json=json.dumps([p.strip() for p in body.exclude_patterns if p.strip()]),
            copy_to_storage=1 if body.copy_to_storage else 0,
            ignore_existing_before=ts if body.watch_new_only else None,
            status="active" if body.enabled else "disabled",
            created_at=ts,
            updated_at=ts,
        )
        session.add(row)
        session.flush()
        fid = row.id
        log_activity(session, "watcher", "Added a watched folder")

    # Sync watchdog observer and trigger initial scan
    request.app.state.watcher.rescan_one(fid)
    with request.app.state.session_factory() as session:
        folder = session.get(WatchedFolder, fid)
        files = session.scalars(select(WatchedFile).where(WatchedFile.folder_id == fid)).all()
        assert folder is not None
        return _folder_out(folder, files)


@router.patch("/watched-folders/{folder_id}", response_model=WatchedFolderOut)
def update_watched_folder(folder_id: int, body: WatchedFolderUpdate, request: Request) -> WatchedFolderOut:
    with request.app.state.session_factory.begin() as session:
        row = session.get(WatchedFolder, folder_id)
        if row is None:
            raise HTTPException(404, "Watched folder not found.")
        if body.label is not None:
            row.label = body.label.strip() or row.label
        if body.recursive is not None:
            row.recursive = 1 if body.recursive else 0
        if body.enabled is not None:
            row.enabled = 1 if body.enabled else 0
            row.status = "active" if body.enabled else "disabled"
        if body.include_extensions is not None:
            row.include_extensions_json = json.dumps(normalize_extensions(body.include_extensions))
        if body.include_patterns is not None:
            row.include_patterns_json = json.dumps([p.strip() for p in body.include_patterns if p.strip()])
        if body.exclude_patterns is not None:
            row.exclude_patterns_json = json.dumps([p.strip() for p in body.exclude_patterns if p.strip()])
        if body.copy_to_storage is not None:
            row.copy_to_storage = 1 if body.copy_to_storage else 0
        row.updated_at = now_iso()
        log_activity(session, "watcher", "Updated watched folder settings")

    request.app.state.watcher.rescan_one(folder_id)
    with request.app.state.session_factory() as session:
        folder = session.get(WatchedFolder, folder_id)
        files = session.scalars(select(WatchedFile).where(WatchedFile.folder_id == folder_id)).all()
        assert folder is not None
        return _folder_out(folder, files)


@router.delete("/watched-folders/{folder_id}", status_code=204)
def delete_watched_folder(folder_id: int, request: Request) -> None:
    """Stop watching a folder and remove its history records. Originals on disk are never touched."""
    with request.app.state.session_factory.begin() as session:
        row = session.get(WatchedFolder, folder_id)
        if row is None:
            raise HTTPException(404, "Watched folder not found.")
        session.execute(delete(WatchedFile).where(WatchedFile.folder_id == folder_id))
        session.delete(row)
        log_activity(session, "watcher", "Removed a watched folder")
    request.app.state.watcher.sync_watches()


@router.post("/watched-folders/rescan")
def rescan_all_folders(request: Request) -> dict[str, object]:
    counts = request.app.state.watcher.rescan_all()
    return {"folders_scanned": len(counts), "counts": counts}


@router.post("/watched-folders/{folder_id}/rescan")
def rescan_one_folder(folder_id: int, request: Request) -> dict[str, object]:
    with request.app.state.session_factory() as session:
        if session.get(WatchedFolder, folder_id) is None:
            raise HTTPException(404, "Watched folder not found.")
    counts = request.app.state.watcher.rescan_one(folder_id)
    return {"folder_id": folder_id, "counts": counts}


@router.get("/watched-folders/files", response_model=list[WatchedFileOut])
def list_watched_files(
    request: Request,
    folder_id: int | None = None,
    status: str | None = None,
    limit: int = 300,
) -> list[WatchedFileOut]:
    limit = max(1, min(limit, 1000))
    with request.app.state.session_factory() as session:
        stmt = select(WatchedFile).order_by(WatchedFile.last_seen_at.desc(), WatchedFile.id.desc())
        if folder_id is not None:
            stmt = stmt.where(WatchedFile.folder_id == folder_id)
        if status:
            stmt = stmt.where(WatchedFile.status == status)
        rows = session.scalars(stmt.limit(limit)).all()
        return [_file_out(r) for r in rows]


@router.post("/watched-folders/files/{file_id}/process", response_model=ProcessResultOut)
def process_watched_file(file_id: int, request: Request) -> ProcessResultOut:
    data_dir = request.app.state.settings.data_dir
    with request.app.state.session_factory.begin() as session:
        wf = session.get(WatchedFile, file_id)
        if wf is None:
            raise HTTPException(404, "Watched file record not found.")
        if wf.ignored:
            raise HTTPException(409, "This file is ignored. Unignore it before processing.")
        folder = session.get(WatchedFolder, wf.folder_id)
        copy_opt = bool(folder.copy_to_storage) if folder is not None else False
        outcome = ingest(wf.path, session, data_dir, watched_file=wf, copy_to_storage=copy_opt)
        session.flush()
        return ProcessResultOut(file=_file_out(wf), import_id=outcome.import_id, status=outcome.status)


@router.post("/watched-folders/files/process-pending")
def process_pending_files(request: Request, folder_id: int | None = None) -> dict[str, int]:
    data_dir = request.app.state.settings.data_dir
    summary = {"processed": 0, "duplicate": 0, "needs_review": 0, "failed": 0}
    with request.app.state.session_factory.begin() as session:
        stmt = select(WatchedFile).where(
            WatchedFile.ignored == 0,
            WatchedFile.status.in_(("new", "updated")),
        )
        if folder_id is not None:
            stmt = stmt.where(WatchedFile.folder_id == folder_id)
        pending = session.scalars(stmt.order_by(WatchedFile.id)).all()
        folders = {f.id: f for f in session.scalars(select(WatchedFolder)).all()}
        for wf in pending:
            folder = folders.get(wf.folder_id)
            copy_opt = bool(folder.copy_to_storage) if folder is not None else False
            outcome = ingest(wf.path, session, data_dir, watched_file=wf, copy_to_storage=copy_opt)
            if outcome.status in summary:
                summary[outcome.status] += 1
    return summary


@router.post("/watched-folders/files/{file_id}/ignore", response_model=WatchedFileOut)
def set_watched_file_ignored(file_id: int, body: IgnoreRequest, request: Request) -> WatchedFileOut:
    with request.app.state.session_factory.begin() as session:
        wf = session.get(WatchedFile, file_id)
        if wf is None:
            raise HTTPException(404, "Watched file record not found.")
        wf.ignored = 1 if body.ignored else 0
        if body.ignored:
            wf.status = "ignored"
            wf.error_code = None
            wf.error_message = "Ignored by user."
        else:
            wf.status = "new"
            wf.error_code = None
            wf.error_message = None
        session.flush()
        return _file_out(wf)
