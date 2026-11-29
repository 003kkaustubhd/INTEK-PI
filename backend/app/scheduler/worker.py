"""Standalone always-on background worker process (APScheduler 3.x, M7).

Run directly as:
    python -m app.scheduler.worker --data-dir <path>

Features:
- Survives desktop window close; shares SQLite in WAL mode with the FastAPI backend.
- Single-instance file lock prevents duplicate workers on the same data directory.
- Misfire coalescing & catch-up (misfire_grace_time=24h) for sleep/wake/reboot.
- Crash recovery on startup (resumes any 'running' AutomationRun rows).
- Graceful shutdown on SIGINT / SIGTERM.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import signal
import sys
import threading
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.app_settings import now_iso
from app.core.logging import configure_logging
from app.database.engine import create_db_engine, init_database
from app.database.models import AutomationRecipe, WatchedFolder, WorkerHeartbeat
from app.importers.watcher import FileStabilityTracker, scan_folder
from app.integrations.gmail.credentials import KeyringCredentialStore
from app.integrations.gmail.service import GmailService
from app.scheduler.notifications import check_staleness_alerts, prune_old_runs
from app.scheduler.orchestrator import resume_interrupted_runs, run_recipe
from app.scheduler.os_service import is_os_service_installed

log = logging.getLogger("kpi.worker")


class SingleInstanceLock:
    """Cross-platform non-blocking exclusive file lock."""

    def __init__(self, lock_path: Path) -> None:
        self.lock_path = lock_path
        self._fh: Any = None

    def acquire(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = self.lock_path.open("a+b")
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0)
                if fh.tell() == 0:
                    fh.write(b"0")
                    fh.flush()
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._fh = fh
            return True
        except OSError:
            fh.close()
            return False

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            self._fh.close()
        except OSError:
            pass
        self._fh = None


def build_cron_trigger(triggers_cfg: dict[str, Any]) -> CronTrigger | None:
    """Build an APScheduler 3.x CronTrigger from a recipe's trigger config."""
    kind = str(triggers_cfg.get("schedule_kind") or "daily").lower()
    if kind == "none":
        return None
    tz_name = str(triggers_cfg.get("timezone") or "UTC")
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("UTC")

    time_str = str(triggers_cfg.get("time_hhmm") or "08:00")
    try:
        hour_s, minute_s = time_str.split(":")
        hour, minute = max(0, min(23, int(hour_s))), max(0, min(59, int(minute_s)))
    except Exception:
        hour, minute = 8, 0

    if kind == "daily":
        return CronTrigger(hour=hour, minute=minute, timezone=tz)
    if kind == "weekly":
        dow = str(triggers_cfg.get("day_of_week") or "mon")
        return CronTrigger(day_of_week=dow, hour=hour, minute=minute, timezone=tz)
    if kind == "monthly":
        dom = max(1, min(28, int(triggers_cfg.get("day_of_month") or 1)))
        return CronTrigger(day=dom, hour=hour, minute=minute, timezone=tz)
    if kind == "cron":
        expr = str(triggers_cfg.get("cron_expr") or "").strip()
        if expr:
            return CronTrigger.from_crontab(expr, timezone=tz)
    return None


class AutomationWorker:
    """Manages APScheduler jobs, email polling, watched-folder triggers, heartbeat, and crash recovery."""

    def __init__(
        self,
        session_factory: sessionmaker,
        data_dir: Path,
        *,
        gmail_service: GmailService | None = None,
        worker_id: str = "primary",
    ) -> None:
        self.session_factory = session_factory
        self.data_dir = data_dir
        self.worker_id = worker_id
        self.gmail_service = gmail_service or GmailService(KeyringCredentialStore())
        self.stability = FileStabilityTracker(stability_seconds=1.5)
        self._started_at = now_iso()
        self._active_jobs = 0
        self._active_lock = threading.Lock()
        self.scheduler = BackgroundScheduler(
            executors={"default": ThreadPoolExecutor(max_workers=2)},
            job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 86_400},
        )

    def start(self, *, recover_crashed: bool = True) -> None:
        self.scheduler.start()
        if recover_crashed:
            resume_interrupted_runs(self.session_factory, self.data_dir, gmail_service=self.gmail_service)
        self.sync_jobs()
        self.scheduler.add_job(
            self._maintenance_tick,
            trigger=IntervalTrigger(seconds=30),
            id="__maintenance__",
            replace_existing=True,
        )
        self.write_heartbeat("running")

    def stop(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=True)
        self.write_heartbeat("stopped")

    def _run_job(self, recipe_id: int, trigger_type: str) -> None:
        with self._active_lock:
            self._active_jobs += 1
        try:
            run_recipe(
                self.session_factory,
                self.data_dir,
                recipe_id,
                trigger_type=trigger_type,
                gmail_service=self.gmail_service,
            )
        finally:
            with self._active_lock:
                self._active_jobs = max(0, self._active_jobs - 1)
            self.write_heartbeat("running")

    def _folder_trigger_tick(self, recipe_id: int, folder_ids: list[int]) -> None:
        new_found = 0
        with self.session_factory.begin() as s:
            for fid in folder_ids:
                folder = s.get(WatchedFolder, fid)
                if folder and folder.enabled:
                    counts = scan_folder(s, folder, self.stability)
                    new_found += counts.get("new", 0) + counts.get("updated", 0)
        if new_found > 0:
            self._run_job(recipe_id, "folder_event")

    def sync_jobs(self) -> list[dict[str, Any]]:
        """Sync APScheduler jobs with enabled, non-paused recipes in SQLite."""
        with self.session_factory() as s:
            recipes = s.scalars(select(AutomationRecipe).order_by(AutomationRecipe.id)).all()

        desired_ids: set[str] = {"__maintenance__"}
        for rec in recipes:
            if not rec.enabled or rec.paused_reason:
                continue
            triggers_cfg = json.loads(rec.triggers_json)
            sources_cfg = json.loads(rec.sources_json)

            # 1. Schedule trigger (daily / weekly / monthly / cron)
            cron_trig = build_cron_trigger(triggers_cfg)
            if cron_trig is not None:
                jid = f"recipe:{rec.id}:schedule"
                desired_ids.add(jid)
                self.scheduler.add_job(
                    self._run_job,
                    trigger=cron_trig,
                    args=[rec.id, "schedule"],
                    id=jid,
                    replace_existing=True,
                )

            # 2. Email polling trigger (every N minutes)
            poll_min = int(triggers_cfg.get("poll_email_minutes") or 0)
            if poll_min > 0 and (sources_cfg.get("gmail") or {}).get("enabled"):
                jid = f"recipe:{rec.id}:email_poll"
                desired_ids.add(jid)
                self.scheduler.add_job(
                    self._run_job,
                    trigger=IntervalTrigger(minutes=max(1, poll_min)),
                    args=[rec.id, "email_poll"],
                    id=jid,
                    replace_existing=True,
                )

            # 3. Watched-folder trigger
            fids = [int(x) for x in (sources_cfg.get("watched_folder_ids") or [])]
            if fids and triggers_cfg.get("watch_folders", True):
                jid = f"recipe:{rec.id}:folder"
                desired_ids.add(jid)
                self.scheduler.add_job(
                    self._folder_trigger_tick,
                    trigger=IntervalTrigger(seconds=30),
                    args=[rec.id, fids],
                    id=jid,
                    replace_existing=True,
                )

        # Remove stale jobs
        for job in list(self.scheduler.get_jobs()):
            if job.id not in desired_ids:
                self.scheduler.remove_job(job.id)

        return self.scheduled_jobs_summary()

    def scheduled_jobs_summary(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for job in self.scheduler.get_jobs():
            if job.id.startswith("__"):
                continue
            nrt = getattr(job, "next_run_time", None)
            out.append(
                {
                    "job_id": job.id,
                    "next_run_at": nrt.isoformat() if nrt else None,
                }
            )
        return out

    def write_heartbeat(self, status: str) -> None:
        free_mb = int(shutil.disk_usage(str(self.data_dir)).free // (1024 * 1024))
        jobs_json = json.dumps(self.scheduled_jobs_summary())
        os_inst = 1 if is_os_service_installed() else 0
        with self.session_factory.begin() as s:
            hb = s.get(WorkerHeartbeat, self.worker_id)
            if hb is None:
                hb = WorkerHeartbeat(
                    worker_id=self.worker_id,
                    pid=os.getpid(),
                    status=status,
                    started_at=self._started_at,
                    last_heartbeat_at=now_iso(),
                    active_jobs=self._active_jobs,
                    scheduled_jobs_json=jobs_json,
                    disk_free_mb=free_mb,
                    os_service_installed=os_inst,
                )
                s.add(hb)
            else:
                hb.pid = os.getpid()
                hb.status = status
                hb.last_heartbeat_at = now_iso()
                hb.active_jobs = self._active_jobs
                hb.scheduled_jobs_json = jobs_json
                hb.disk_free_mb = free_mb
                hb.os_service_installed = os_inst

    def _maintenance_tick(self) -> None:
        try:
            self.sync_jobs()
            with self.session_factory.begin() as s:
                check_staleness_alerts(s)
                prune_old_runs(s, retention_days=90)
            self.write_heartbeat("running")
        except Exception:
            log.exception("Worker maintenance tick failed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="INTEK-PI always-on automation worker")
    parser.add_argument("--data-dir", required=True, help="App data directory containing intek_pi.db")
    args = parser.parse_args(argv)

    data_dir = Path(args.data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    configure_logging(data_dir / "logs")

    lock = SingleInstanceLock(data_dir / "worker.lock")
    if not lock.acquire():
        log.info("Another INTEK-PI worker is already running for %s; exiting.", data_dir)
        return 0

    engine = create_db_engine(data_dir / "intek_pi.db")
    init_database(engine)
    sf = sessionmaker(engine, expire_on_commit=False)
    worker = AutomationWorker(sf, data_dir)

    stop_event = threading.Event()

    def _handle_sig(_sig, _frame) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)

    try:
        worker.start()
        log.info("INTEK-PI background worker started (pid=%s)", os.getpid())
        while not stop_event.wait(1.0):
            pass
    finally:
        worker.stop()
        engine.dispose()
        lock.release()
        log.info("INTEK-PI background worker stopped cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
