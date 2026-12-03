"""Local watched-folder monitoring, safe file-stability detection, and idempotent ingest (M6A).

Zero network activity. Originals are referenced in place by default and are NEVER
modified, moved, or deleted. An optional per-folder `copy_to_storage` setting (OFF
by default) makes a read-only copy into `<app_data>/storage/` when explicitly enabled.
"""

from __future__ import annotations

import fnmatch
import json
import logging
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from app.api.imports import _summary as import_summary_dict
from app.core.app_settings import log_activity, now_iso
from app.database.models import ImportedFile, WatchedFile, WatchedFolder
from app.importers.base import ImportFailure
from app.importers.limits import Limits
from app.importers.service import parse_file, sha256_file

log = logging.getLogger("kpi.watcher")

DEFAULT_INCLUDE_EXTENSIONS: tuple[str, ...] = (
    "csv", "tsv", "xlsx", "xlsm", "xls", "docx", "pdf",
    "sqlite", "sqlite3", "db", "sql", "json", "txt",
    "png", "jpg", "jpeg", "tif", "tiff",
)
DEFAULT_EXCLUDE_PATTERNS: tuple[str, ...] = (
    "~$*", "*.tmp", "*.part", "*.crdownload", ".DS_Store", "Thumbs.db",
)


def normalize_extensions(exts: list[str]) -> list[str]:
    out: list[str] = []
    for e in exts:
        clean = e.strip().lower().lstrip(".")
        if clean and clean not in out:
            out.append(clean)
    return out


def matches_folder_rules(
    path: Path,
    include_extensions: list[str],
    include_patterns: list[str],
    exclude_patterns: list[str],
) -> bool:
    """Return True if a file's name/extension passes include & exclude rules."""
    name = path.name
    name_low = name.lower()

    for pat in exclude_patterns:
        p = pat.strip().lower()
        if p and fnmatch.fnmatch(name_low, p):
            return False

    if include_extensions:
        ext = path.suffix.lower().lstrip(".")
        if ext not in {e.lower().lstrip(".") for e in include_extensions}:
            return False

    if include_patterns:
        if not any(fnmatch.fnmatch(name_low, p.strip().lower()) for p in include_patterns if p.strip()):
            return False

    return True


def _is_readable(path: Path) -> bool:
    """Verify the file can be opened read-only without a sharing/lock error."""
    try:
        with path.open("rb") as fh:
            fh.read(1)
        return True
    except OSError:
        return False


@dataclass
class _StabilityEntry:
    size_bytes: int
    mtime_ns: int
    last_changed_at: float


class FileStabilityTracker:
    """Debounces file changes and requires size + mtime to remain unchanged before reading.

    Prevents reading half-copied or still-downloading files.
    """

    def __init__(self, stability_seconds: float = 1.5, clock: Callable[[], float] = time.monotonic) -> None:
        self.stability_seconds = max(0.0, stability_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._seen: dict[str, _StabilityEntry] = {}

    def check(self, path: Path) -> tuple[str, int, int]:
        """Return (state, size_bytes, mtime_ns) where state is one of:
        'stable', 'unstable', 'locked', 'missing'.
        """
        key = str(path)
        try:
            st = path.stat()
        except OSError:
            with self._lock:
                self._seen.pop(key, None)
            return "missing", 0, 0

        now = self._clock()
        with self._lock:
            prev = self._seen.get(key)
            if prev is None or prev.size_bytes != st.st_size or prev.mtime_ns != st.st_mtime_ns:
                self._seen[key] = _StabilityEntry(st.st_size, st.st_mtime_ns, now)
                if self.stability_seconds > 0:
                    return "unstable", st.st_size, st.st_mtime_ns
            else:
                if (now - prev.last_changed_at) < self.stability_seconds:
                    return "unstable", st.st_size, st.st_mtime_ns

        if not _is_readable(path):
            return "locked", st.st_size, st.st_mtime_ns
        return "stable", st.st_size, st.st_mtime_ns

    def forget(self, path: Path) -> None:
        with self._lock:
            self._seen.pop(str(path), None)


def _iter_folder_files(folder_path: Path, recursive: bool) -> list[Path]:
    found: list[Path] = []
    if recursive:
        for p in folder_path.rglob("*"):
            if p.is_file():
                found.append(p)
    else:
        for p in folder_path.iterdir():
            if p.is_file():
                found.append(p)
    return found


def scan_folder(
    session: Session,
    folder: WatchedFolder,
    stability: FileStabilityTracker,
    *,
    limits: Limits | None = None,
) -> dict[str, int]:
    """Scan one watched folder, update WatchedFile rows, and return event counts.

    Safe against disappearing folders (network drives), locked files, half-copied files,
    renamed files, oversized files, duplicates, and modified files. Originals are NEVER altered.
    """
    lim = limits or Limits.from_env()
    ts = now_iso()
    folder_path = Path(folder.path)
    counts = {"new": 0, "updated": 0, "duplicate": 0, "unstable": 0, "locked": 0, "too_large": 0, "missing": 0}

    if not folder.enabled:
        folder.status = "disabled"
        return counts

    if not folder_path.exists() or not folder_path.is_dir():
        folder.status = "missing"
        folder.last_error = "Folder is currently unavailable or disconnected."
        folder.last_scanned_at = ts
        folder.updated_at = ts
        return counts

    # Folder exists (or reappeared!)
    if folder.status == "missing":
        log_activity(session, "watcher", "A previously missing watched folder reappeared")
    folder.status = "active"
    folder.last_error = None
    folder.last_scanned_at = ts
    folder.updated_at = ts

    include_exts = json.loads(folder.include_extensions_json)
    include_pats = json.loads(folder.include_patterns_json)
    exclude_pats = json.loads(folder.exclude_patterns_json)

    cutoff_ns: int | None = None
    if folder.ignore_existing_before:
        try:
            from datetime import datetime

            cutoff_ns = int(datetime.fromisoformat(folder.ignore_existing_before).timestamp() * 1_000_000_000)
        except ValueError:
            cutoff_ns = None

    try:
        disk_files = _iter_folder_files(folder_path, bool(folder.recursive))
    except OSError:
        folder.status = "missing"
        folder.last_error = "Could not read folder contents (disconnected or permission denied)."
        return counts

    existing_rows = session.scalars(select(WatchedFile).where(WatchedFile.folder_id == folder.id)).all()
    by_path: dict[str, WatchedFile] = {r.path: r for r in existing_rows}
    seen_paths: set[str] = set()

    for fpath in disk_files:
        if not matches_folder_rules(fpath, include_exts, include_pats, exclude_pats):
            continue
        pstr = str(fpath.resolve())
        row = by_path.get(pstr)

        if row is None and cutoff_ns is not None:
            try:
                if fpath.stat().st_mtime_ns < cutoff_ns:
                    continue
            except OSError:
                continue

        seen_paths.add(pstr)

        if row is not None and row.ignored:
            row.last_seen_at = ts
            continue

        state, size_bytes, mtime_ns = stability.check(fpath)
        if state == "missing":
            continue
        if state == "unstable":
            # Half-copied or still changing: do NOT mark ready or read content yet!
            counts["unstable"] += 1
            continue

        if row is None:
            row = WatchedFile(
                folder_id=folder.id,
                path=pstr,
                display_name=fpath.name,
                size_bytes=size_bytes,
                mtime_ns=mtime_ns,
                status="new",
                ignored=0,
                first_seen_at=ts,
                last_seen_at=ts,
            )
            session.add(row)
            by_path[pstr] = row
        else:
            row.last_seen_at = ts

        if size_bytes > lim.max_file_bytes:
            row.size_bytes = size_bytes
            row.mtime_ns = mtime_ns
            row.status = "too_large"
            row.error_code = "file_too_large"
            row.error_message = f"File exceeds the {lim.max_file_bytes // (1024 * 1024)} MB limit."
            counts["too_large"] += 1
            continue

        if state == "locked":
            row.size_bytes = size_bytes
            row.mtime_ns = mtime_ns
            row.status = "locked"
            row.error_code = "file_locked"
            row.error_message = "File is currently locked by another process; will retry automatically."
            counts["locked"] += 1
            continue

        # Fast-path skip hashing if already hashed & (size, mtime) unchanged and terminal status.
        if (
            row.sha256 is not None
            and row.size_bytes == size_bytes
            and row.mtime_ns == mtime_ns
            and row.status in ("processed", "duplicate", "needs_review", "new", "updated")
        ):
            continue

        try:
            digest = sha256_file(fpath)
        except OSError:
            row.status = "locked"
            row.error_code = "read_error"
            row.error_message = "File could not be read; will retry on next scan."
            counts["locked"] += 1
            continue

        row.size_bytes = size_bytes
        row.mtime_ns = mtime_ns

        # Check if content changed on a previously processed/reviewed file
        if row.sha256 is not None and row.sha256 != digest and row.status in ("processed", "needs_review", "failed"):
            row.previous_sha256 = row.sha256
            row.sha256 = digest
            row.status = "updated"
            row.error_code = None
            row.error_message = "File content changed since last processing; click Process to reprocess."
            counts["updated"] += 1
            continue

        row.sha256 = digest
        row.error_code = None
        row.error_message = None

        # Duplicate detection by content hash (against already-imported files or other watched files)
        existing_imp = session.scalar(select(ImportedFile).where(ImportedFile.sha256 == digest))
        if existing_imp is not None and row.import_id != existing_imp.id:
            row.import_id = existing_imp.id
            row.status = "duplicate"
            row.error_message = "Identical content already imported."
            counts["duplicate"] += 1
            continue

        if row.status in ("locked", "missing", "too_large"):
            row.status = "new"
        if row.status == "new":
            counts["new"] += 1

    # Detect renamed / removed files that were not yet processed
    for pstr, row in by_path.items():
        if pstr not in seen_paths and not row.ignored and row.status not in ("processed", "duplicate", "missing"):
            row.status = "missing"
            row.error_code = "file_missing"
            row.error_message = "File was moved, renamed, or removed from the watched folder."
            counts["missing"] += 1

    session.flush()
    return counts


@dataclass(frozen=True)
class IngestOutcome:
    watched_file_id: int | None
    import_id: int | None
    status: str  # processed | duplicate | needs_review | failed
    sha256: str | None
    error_code: str | None = None
    error_message: str | None = None


def ingest(
    file: Path | str,
    session: Session,
    data_dir: Path,
    *,
    watched_file: WatchedFile | None = None,
    copy_to_storage: bool = False,
    limits: Limits | None = None,
) -> IngestOutcome:
    """Idempotent file-ingestion entry point (M6A -> M7 hand-off).

    Reads the file in place by default (never altering the original). When
    `copy_to_storage=True`, copies read-only into `<data_dir>/storage/` first.
    """
    fpath = Path(file).resolve()
    lim = limits or Limits.from_env()
    ts = now_iso()

    if not fpath.is_file():
        if watched_file is not None:
            watched_file.status = "failed"
            watched_file.error_code = "file_missing"
            watched_file.error_message = "File no longer exists at its location."
        return IngestOutcome(
            watched_file.id if watched_file else None, None, "failed", None, "file_missing", "File not found."
        )

    size = fpath.stat().st_size
    if size > lim.max_file_bytes:
        msg = f"File exceeds the {lim.max_file_bytes // (1024 * 1024)} MB limit."
        if watched_file is not None:
            watched_file.status = "failed"
            watched_file.error_code = "file_too_large"
            watched_file.error_message = msg
        return IngestOutcome(watched_file.id if watched_file else None, None, "failed", None, "file_too_large", msg)

    if watched_file is not None:
        watched_file.status = "processing"
        session.flush()

    try:
        digest = sha256_file(fpath)
    except OSError:
        msg = "File is locked or unreadable."
        if watched_file is not None:
            watched_file.status = "failed"
            watched_file.error_code = "file_locked"
            watched_file.error_message = msg
        return IngestOutcome(watched_file.id if watched_file else None, None, "failed", None, "file_locked", msg)

    # Idempotency check by content hash
    existing = session.scalar(select(ImportedFile).where(ImportedFile.sha256 == digest))
    if existing is not None:
        final_status = "processed" if (watched_file and watched_file.import_id == existing.id) else "duplicate"
        if watched_file is not None:
            watched_file.sha256 = digest
            watched_file.import_id = existing.id
            watched_file.status = final_status
            watched_file.processed_at = watched_file.processed_at or ts
            watched_file.error_code = None
            watched_file.error_message = None if final_status == "processed" else "Identical content already imported."
        return IngestOutcome(watched_file.id if watched_file else None, existing.id, final_status, digest)

    # Optional copy into app storage (OFF by default; original is never altered)
    parse_target = fpath
    stored_path: str | None = None
    if copy_to_storage:
        storage_dir = data_dir / "storage"
        storage_dir.mkdir(parents=True, exist_ok=True)
        dest = storage_dir / f"{digest[:16]}_{fpath.name}"
        if not dest.exists():
            shutil.copy2(fpath, dest)
        parse_target = dest
        stored_path = str(dest)

    tmp_root = data_dir / "tmp"
    imp_row = ImportedFile(
        sha256=digest,
        path=str(parse_target),
        display_name=fpath.name,
        kind=None,
        size_bytes=size,
        status="imported",
        imported_at=ts,
        summary="{}",
    )
    try:
        result = parse_file(parse_target, lim, tmp_root=tmp_root)
        imp_row.kind = result.kind
        imp_row.summary = json.dumps(import_summary_dict(result))
        session.add(imp_row)
        session.flush()

        needs_review = bool(result.warnings) or (len(result.tables) == 0 and len(result.text.strip()) == 0)
        wf_status = "needs_review" if needs_review else "processed"
        if watched_file is not None:
            watched_file.sha256 = digest
            watched_file.stored_path = stored_path
            watched_file.import_id = imp_row.id
            watched_file.status = wf_status
            watched_file.processed_at = ts
            watched_file.error_code = result.warnings[0].code if result.warnings else None
            watched_file.error_message = result.warnings[0].message if result.warnings else None
        log_activity(session, "watcher", f"Ingested a watched {result.kind.upper()} file ({len(result.tables)} table(s))")
        return IngestOutcome(watched_file.id if watched_file else None, imp_row.id, wf_status, digest)
    except ImportFailure as exc:
        imp_row.status = "rejected"
        imp_row.error_code = exc.code
        imp_row.error_message = exc.message
        session.add(imp_row)
        session.flush()
        if watched_file is not None:
            watched_file.sha256 = digest
            watched_file.stored_path = stored_path
            watched_file.import_id = imp_row.id
            watched_file.status = "failed"
            watched_file.processed_at = ts
            watched_file.error_code = exc.code
            watched_file.error_message = exc.message
        log_activity(session, "watcher", f"Watched file failed validation: {exc.code}")
        return IngestOutcome(
            watched_file.id if watched_file else None, imp_row.id, "failed", digest, exc.code, exc.message
        )
    except Exception:
        log.exception("Unexpected watcher ingest error")
        msg = "The file could not be read because of an unexpected error."
        if watched_file is not None:
            watched_file.status = "failed"
            watched_file.error_code = "internal_error"
            watched_file.error_message = msg
        return IngestOutcome(watched_file.id if watched_file else None, None, "failed", digest, "internal_error", msg)


class _DebounceHandler(FileSystemEventHandler):
    def __init__(self, on_touch: Callable[[int], None], folder_id: int) -> None:
        super().__init__()
        self._on_touch = on_touch
        self._folder_id = folder_id

    def on_any_event(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._on_touch(self._folder_id)


class FolderWatcherManager:
    """Runs watchdog observers + periodic fallback rescans for all enabled watched folders."""

    def __init__(
        self,
        session_factory: sessionmaker,
        data_dir: Path,
        *,
        stability_seconds: float = 1.5,
        rescan_interval: float = 15.0,
    ) -> None:
        self._session_factory = session_factory
        self._data_dir = data_dir
        self.stability = FileStabilityTracker(stability_seconds=stability_seconds)
        self._rescan_interval = rescan_interval
        self._observer: Observer | None = None
        self._watches: dict[int, object] = {}
        self._dirty_folders: set[int] = set()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._observer = Observer()
        self._observer.daemon = True
        self._observer.start()
        self.sync_watches()
        self._thread = threading.Thread(target=self._loop, name="kpi-folder-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout=3)
            except Exception:
                pass
            self._observer = None
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None
        with self._lock:
            self._watches.clear()

    def _mark_dirty(self, folder_id: int) -> None:
        with self._lock:
            self._dirty_folders.add(folder_id)

    def sync_watches(self) -> None:
        """Align active watchdog observers with enabled WatchedFolder rows in SQLite."""
        obs = self._observer
        if obs is None:
            return
        with self._session_factory() as session:
            folders = session.scalars(select(WatchedFolder)).all()

        desired: dict[int, WatchedFolder] = {
            f.id: f for f in folders if f.enabled and Path(f.path).is_dir()
        }
        with self._lock:
            for fid in list(self._watches.keys()):
                if fid not in desired:
                    try:
                        obs.unschedule(self._watches.pop(fid))
                    except Exception:
                        self._watches.pop(fid, None)
            for fid, f in desired.items():
                if fid not in self._watches:
                    try:
                        handler = _DebounceHandler(self._mark_dirty, fid)
                        self._watches[fid] = obs.schedule(handler, f.path, recursive=bool(f.recursive))
                    except OSError:
                        log.warning("Could not attach watchdog observer to folder id=%s", fid)

    def rescan_all(self) -> dict[int, dict[str, int]]:
        results: dict[int, dict[str, int]] = {}
        with self._session_factory.begin() as session:
            folders = session.scalars(select(WatchedFolder).order_by(WatchedFolder.id)).all()
            for f in folders:
                results[f.id] = scan_folder(session, f, self.stability)
        self.sync_watches()
        return results

    def rescan_one(self, folder_id: int) -> dict[str, int]:
        with self._session_factory.begin() as session:
            folder = session.get(WatchedFolder, folder_id)
            if folder is None:
                return {}
            res = scan_folder(session, folder, self.stability)
        self.sync_watches()
        return res

    def _loop(self) -> None:
        last_full = 0.0
        while not self._stop_event.wait(0.5):
            now = time.monotonic()
            dirty: set[int]
            with self._lock:
                dirty = set(self._dirty_folders)
                self._dirty_folders.clear()
            if now - last_full >= self._rescan_interval:
                try:
                    self.rescan_all()
                except Exception:
                    log.exception("Periodic folder rescan failed")
                last_full = now
            elif dirty:
                for fid in dirty:
                    try:
                        self.rescan_one(fid)
                    except Exception:
                        log.exception("Debounced folder scan failed for folder id=%s", fid)
