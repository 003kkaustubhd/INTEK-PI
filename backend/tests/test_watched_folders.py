"""M6A Local Folder Import tests: stability, patterns, duplicates, changes, missing/reappearing folders,
originals untouched, optional copy-to-storage, live watchdog, and API endpoints.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from unittest.mock import patch

from sqlalchemy.orm import sessionmaker

from app.core.app_settings import now_iso
from app.database.engine import create_db_engine, init_database
from app.database.models import WatchedFile, WatchedFolder
from app.importers.limits import Limits
from app.importers.service import sha256_file
from app.importers.watcher import (
    DEFAULT_EXCLUDE_PATTERNS,
    DEFAULT_INCLUDE_EXTENSIONS,
    FileStabilityTracker,
    ingest,
    matches_folder_rules,
    scan_folder,
)
from tests.conftest import AUTH

SAMPLES = Path(__file__).resolve().parents[2] / "resources" / "sample_data"


def _make_session_factory(tmp_path: Path):
    engine = create_db_engine(tmp_path / "watcher_test.db")
    init_database(engine)
    return sessionmaker(engine, expire_on_commit=False), engine


def test_include_and_exclude_patterns() -> None:
    exts = ["csv", "xlsx"]
    inc = ["kpi_*.csv", "*summary*.xlsx"]
    exc = list(DEFAULT_EXCLUDE_PATTERNS)

    assert matches_folder_rules(Path("kpi_q1.csv"), exts, inc, exc) is True
    assert matches_folder_rules(Path("Q1_summary_2026.xlsx"), exts, inc, exc) is True
    assert matches_folder_rules(Path("notes.csv"), exts, inc, exc) is False  # fails include pattern
    assert matches_folder_rules(Path("kpi_q1.pdf"), exts, inc, exc) is False  # fails extension
    assert matches_folder_rules(Path("~$kpi_q1.xlsx"), exts, [], exc) is False  # excluded Office lock file
    assert matches_folder_rules(Path("kpi_q1.csv.part"), [], [], exc) is False  # excluded partial download


def test_file_stability_waits_for_half_copied_file(tmp_path: Path) -> None:
    now = [100.0]
    tracker = FileStabilityTracker(stability_seconds=2.0, clock=lambda: now[0])
    f = tmp_path / "incoming.csv"
    f.write_text("emp,target,actual\nE1,100,", encoding="utf-8")

    # First observation -> unstable (still being copied)
    state, _, _ = tracker.check(f)
    assert state == "unstable"

    # 1.0s later, still below threshold -> unstable
    now[0] += 1.0
    state, _, _ = tracker.check(f)
    assert state == "unstable"

    # More bytes arrive -> timer resets -> unstable
    with f.open("a", encoding="utf-8") as fh:
        fh.write("110\n")
    now[0] += 1.5
    state, _, _ = tracker.check(f)
    assert state == "unstable"

    # 2.1s with no further changes -> stable!
    now[0] += 2.1
    state, size, _ = tracker.check(f)
    assert state == "stable"
    assert size == f.stat().st_size


def test_duplicates_changes_originals_untouched_and_copy_option(tmp_path: Path) -> None:
    sf, engine = _make_session_factory(tmp_path)
    try:
        drop = tmp_path / "dropzone"
        drop.mkdir()
        data_dir = tmp_path / "appdata"
        data_dir.mkdir()

        f1 = drop / "kpi_q1.csv"
        shutil.copyfile(SAMPLES / "kpi_q1_emp_id.csv", f1)
        orig_hash = sha256_file(f1)
        orig_mtime = f1.stat().st_mtime_ns

        stability = FileStabilityTracker(stability_seconds=0.0)
        ts = now_iso()

        with sf.begin() as session:
            folder = WatchedFolder(
                path=str(drop.resolve()),
                label="Dropzone",
                recursive=1,
                enabled=1,
                include_extensions_json='["csv"]',
                include_patterns_json="[]",
                exclude_patterns_json='["~$*", "*.tmp"]',
                copy_to_storage=0,  # in-place by default
                status="active",
                created_at=ts,
                updated_at=ts,
            )
            session.add(folder)
            session.flush()

            # 1. Initial scan detects new file
            counts = scan_folder(session, folder, stability)
            assert counts["new"] == 1
            wf1 = session.query(WatchedFile).filter_by(display_name="kpi_q1.csv").one()
            assert wf1.status == "new"
            assert wf1.sha256 == orig_hash

            # 2. Idempotent ingest() processes file in-place (original untouched)
            out1 = ingest(wf1.path, session, data_dir, watched_file=wf1, copy_to_storage=False)
            assert out1.status == "processed"
            assert out1.import_id is not None
            assert wf1.stored_path is None
            assert sha256_file(f1) == orig_hash
            assert f1.stat().st_mtime_ns == orig_mtime

            # Calling ingest() again is idempotent
            out1_again = ingest(wf1.path, session, data_dir, watched_file=wf1, copy_to_storage=False)
            assert out1_again.status == "processed"
            assert out1_again.import_id == out1.import_id

            # 3. Dropping an identical duplicate under a different name is skipped as duplicate
            f_dup = drop / "kpi_q1_copy.csv"
            shutil.copyfile(f1, f_dup)
            counts_dup = scan_folder(session, folder, stability)
            assert counts_dup["duplicate"] == 1
            wf_dup = session.query(WatchedFile).filter_by(display_name="kpi_q1_copy.csv").one()
            assert wf_dup.status == "duplicate"
            assert wf_dup.import_id == out1.import_id

            # 4. Modifying f1 marks it 'updated' and preserves previous_sha256 (never silently overwrites)
            with f1.open("a", encoding="utf-8") as fh:
                fh.write("E1999,New Testperson,Sales,2026-01,Revenue,100,120\n")
            new_hash = sha256_file(f1)
            assert new_hash != orig_hash
            counts_upd = scan_folder(session, folder, stability)
            assert counts_upd["updated"] == 1
            assert wf1.status == "updated"
            assert wf1.previous_sha256 == orig_hash
            assert wf1.sha256 == new_hash

            # 5. Reprocessing with copy_to_storage=True copies into app storage while keeping original untouched
            out_re = ingest(wf1.path, session, data_dir, watched_file=wf1, copy_to_storage=True)
            assert out_re.status == "processed"
            assert wf1.stored_path is not None and Path(wf1.stored_path).is_file()
            assert sha256_file(f1) == new_hash  # original still untouched
    finally:
        engine.dispose()


def test_folder_disappearing_reappearing_locked_and_too_large(tmp_path: Path) -> None:
    sf, engine = _make_session_factory(tmp_path)
    try:
        drop = tmp_path / "network_share"
        drop.mkdir()
        f1 = drop / "kpi.csv"
        shutil.copyfile(SAMPLES / "kpi_q1_emp_id.csv", f1)
        stability = FileStabilityTracker(stability_seconds=0.0)
        ts = now_iso()

        with sf.begin() as session:
            folder = WatchedFolder(
                path=str(drop.resolve()),
                label="Share",
                recursive=0,
                enabled=1,
                include_extensions_json='["csv"]',
                include_patterns_json="[]",
                exclude_patterns_json="[]",
                copy_to_storage=0,
                status="active",
                created_at=ts,
                updated_at=ts,
            )
            session.add(folder)
            session.flush()

            # Locked file check
            with patch("app.importers.watcher._is_readable", return_value=False):
                counts = scan_folder(session, folder, stability)
            assert counts["locked"] == 1
            wf = session.query(WatchedFile).one()
            assert wf.status == "locked"

            # Oversized file check (simulate tiny 10-byte limit)
            tiny_limits = Limits(max_file_bytes=10)
            counts_big = scan_folder(session, folder, stability, limits=tiny_limits)
            assert counts_big["too_large"] == 1
            assert wf.status == "too_large"

            # Folder disappears (e.g. disconnected network drive)
            backup = tmp_path / "network_share_offline"
            drop.rename(backup)
            scan_folder(session, folder, stability)
            assert folder.status == "missing"
            assert folder.last_error is not None

            # Folder reappears -> recovers cleanly and detects file as 'new'
            backup.rename(drop)
            counts_back = scan_folder(session, folder, stability)
            assert folder.status == "active"
            assert folder.last_error is None
            assert counts_back["new"] == 1
            assert wf.status == "new"
    finally:
        engine.dispose()


def test_watched_folders_api_end_to_end_and_live_drop(client, tmp_path: Path) -> None:
    # Auth required
    assert client.get("/api/v1/watched-folders").status_code == 401
    assert client.get("/api/v1/watched-folders/files").status_code == 401
    assert client.post("/api/v1/watched-folders/rescan").status_code == 401

    drop = tmp_path / "live_drop"
    drop.mkdir()

    # Speed up stability window for test determinism
    client.app.state.watcher.stability.stability_seconds = 0.0

    # Add watched folder
    res = client.post("/api/v1/watched-folders", json={"path": str(drop), "label": "Live Drop"}, headers=AUTH)
    assert res.status_code == 200
    fid = res.json()["id"]
    assert res.json()["copy_to_storage"] is False
    assert res.json()["status"] == "active"

    # Drop a file into the watched folder and verify detection (watchdog + rescan)
    dropped = drop / "kpi_live.csv"
    shutil.copyfile(SAMPLES / "kpi_q1_emp_id.csv", dropped)
    orig_hash = sha256_file(dropped)

    # Wait briefly for watchdog or trigger manual rescan
    time.sleep(0.2)
    client.post(f"/api/v1/watched-folders/{fid}/rescan", headers=AUTH)

    files = client.get("/api/v1/watched-folders/files", headers=AUTH).json()
    assert len(files) == 1
    wf_id = files[0]["id"]
    assert files[0]["display_name"] == "kpi_live.csv"
    assert files[0]["status"] == "new"

    # Ignore & Unignore
    ig = client.post(f"/api/v1/watched-folders/files/{wf_id}/ignore", json={"ignored": True}, headers=AUTH)
    assert ig.status_code == 200 and ig.json()["status"] == "ignored"
    unig = client.post(f"/api/v1/watched-folders/files/{wf_id}/ignore", json={"ignored": False}, headers=AUTH)
    assert unig.status_code == 200 and unig.json()["status"] == "new"

    # Manual Process button calls idempotent ingest()
    proc = client.post(f"/api/v1/watched-folders/files/{wf_id}/process", headers=AUTH)
    assert proc.status_code == 200
    assert proc.json()["status"] == "processed"
    assert proc.json()["import_id"] is not None

    # Disable & remove watched folder; original file on disk is untouched!
    patch_res = client.patch(f"/api/v1/watched-folders/{fid}", json={"enabled": False}, headers=AUTH)
    assert patch_res.status_code == 200 and patch_res.json()["enabled"] is False
    assert client.delete(f"/api/v1/watched-folders/{fid}", headers=AUTH).status_code == 204
    assert dropped.is_file() and sha256_file(dropped) == orig_hash
