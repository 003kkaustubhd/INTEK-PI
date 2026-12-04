"""Privacy, storage inventory, retention, and delete-everything API (M8B)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import delete, func, select

from app.core.app_settings import load_settings, log_activity
from app.core.config import resolve_reports_dir
from app.database.models import (
    ActivityLog,
    AutomationException,
    AutomationRecipe,
    AutomationRecipeVersion,
    AutomationRun,
    AutomationRunItem,
    CleaningLogEntry,
    DataQualityIssueRow,
    ExportApproval,
    ExportAuditLog,
    ExportProfile,
    GmailDownload,
    ImportedFile,
    KpiRecord,
    MappingProfile,
    MappingReviewRow,
    NotificationRow,
    ReportHistory,
    WatchedFile,
    WatchedFolder,
)

router = APIRouter()


class DeleteEverythingRequest(BaseModel):
    confirm: str


def _dir_stats(p: Path) -> tuple[int, int]:
    if not p.exists():
        return 0, 0
    total_bytes = 0
    count = 0
    for f in p.rglob("*"):
        if f.is_file():
            count += 1
            try:
                total_bytes += f.stat().st_size
            except OSError:
                pass
    return total_bytes, count


def _clear_dir_contents(p: Path) -> int:
    if not p.exists():
        return 0
    removed = 0
    for child in list(p.iterdir()):
        try:
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)
            removed += 1
        except OSError:
            pass
    return removed


@router.get("/privacy/storage")
def get_storage_inventory(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    data_dir = settings.data_dir
    db_path = settings.db_path
    db_size = db_path.stat().st_size if db_path.is_file() else 0

    with request.app.state.session_factory() as s:
        app_cfg = load_settings(s)
        reports_dir = resolve_reports_dir(data_dir, app_cfg.reports_output_dir)
        reports_bytes, reports_files = _dir_stats(reports_dir)
        logs_bytes, _ = _dir_stats(data_dir / "logs")
        att_bytes, att_files = _dir_stats(data_dir / "gmail_attachments")
        bi_bytes, _ = _dir_stats(data_dir / "bi_exports")
        counts = {
            "imported_files": s.scalar(select(func.count()).select_from(ImportedFile)) or 0,
            "kpi_records": s.scalar(select(func.count()).select_from(KpiRecord)) or 0,
            "cleaning_logs": s.scalar(select(func.count()).select_from(CleaningLogEntry)) or 0,
            "data_quality_issues": s.scalar(select(func.count()).select_from(DataQualityIssueRow)) or 0,
            "report_history": s.scalar(select(func.count()).select_from(ReportHistory)) or 0,
            "automation_runs": s.scalar(select(func.count()).select_from(AutomationRun)) or 0,
            "gmail_downloads": s.scalar(select(func.count()).select_from(GmailDownload)) or 0,
            "export_audit_log": s.scalar(select(func.count()).select_from(ExportAuditLog)) or 0,
        }
        # Per-file processed dataset counts
        per_file_rows = s.execute(
            select(KpiRecord.import_id, KpiRecord.source_file, func.count(KpiRecord.id))
            .group_by(KpiRecord.import_id, KpiRecord.source_file)
            .order_by(KpiRecord.import_id)
        ).all()
        processed_files = [
            {"import_id": int(r[0]), "source_file": str(r[1]), "records": int(r[2])}
            for r in per_file_rows
        ]

    return {
        "data_dir": str(data_dir),
        "db_path": str(db_path),
        "db_size_bytes": db_size,
        "reports_dir": str(reports_dir),
        "reports_size_bytes": reports_bytes,
        "reports_file_count": reports_files,
        "logs_dir": str(data_dir / "logs"),
        "logs_size_bytes": logs_bytes,
        "attachments_dir": str(data_dir / "gmail_attachments"),
        "attachments_size_bytes": att_bytes,
        "attachments_file_count": att_files,
        "bi_exports_size_bytes": bi_bytes,
        "permissions_hardened": bool(getattr(request.app.state, "permissions_hardened", False)),
        "counts": counts,
        "processed_files": processed_files,
    }


@router.delete("/privacy/processed/file/{import_id}")
def delete_processed_for_file(import_id: int, request: Request) -> dict[str, int]:
    """Delete derived/processed data for one imported file. The original file on disk is never touched."""
    with request.app.state.session_factory.begin() as s:
        r1 = s.execute(delete(KpiRecord).where(KpiRecord.import_id == import_id)).rowcount or 0
        r2 = s.execute(delete(CleaningLogEntry).where(CleaningLogEntry.import_id == import_id)).rowcount or 0
        r3 = s.execute(delete(DataQualityIssueRow).where(DataQualityIssueRow.import_id == import_id)).rowcount or 0
        s.execute(delete(MappingReviewRow).where(MappingReviewRow.import_id == import_id))
        log_activity(s, "privacy", f"Deleted processed data for import #{import_id}")
    return {"kpi_records_deleted": int(r1), "cleaning_logs_deleted": int(r2), "issues_deleted": int(r3)}


@router.delete("/privacy/processed")
def delete_all_processed_data(request: Request) -> dict[str, int]:
    """Delete all processed KPI records, cleaning logs, quality issues, and pending reviews."""
    with request.app.state.session_factory.begin() as s:
        r1 = s.execute(delete(KpiRecord)).rowcount or 0
        r2 = s.execute(delete(CleaningLogEntry)).rowcount or 0
        r3 = s.execute(delete(DataQualityIssueRow)).rowcount or 0
        s.execute(delete(MappingReviewRow))
        log_activity(s, "privacy", "Deleted all processed KPI datasets")
    return {"kpi_records_deleted": int(r1), "cleaning_logs_deleted": int(r2), "issues_deleted": int(r3)}


@router.delete("/privacy/reports")
def delete_all_reports(request: Request) -> dict[str, int]:
    """Delete all generated reports on disk inside the reports folder and clear report history."""
    settings = request.app.state.settings
    with request.app.state.session_factory.begin() as s:
        app_cfg = load_settings(s)
        active_reports_dir = resolve_reports_dir(settings.data_dir, app_cfg.reports_output_dir)
        files_removed = _clear_dir_contents(active_reports_dir)
        legacy_dir = settings.data_dir / "reports"
        if legacy_dir.resolve() != active_reports_dir.resolve():
            files_removed += _clear_dir_contents(legacy_dir)
        rows_removed = s.execute(delete(ReportHistory)).rowcount or 0
        log_activity(s, "privacy", "Deleted all generated reports")
    return {
        "files_removed": files_removed,
        "report_history_deleted": int(rows_removed),
        "history_rows_removed": int(rows_removed),
    }


@router.delete("/privacy/logs")
def delete_all_logs(request: Request) -> dict[str, int]:
    """Clear in-app activity/audit/notification logs and truncate log files on disk."""
    data_dir = request.app.state.settings.data_dir
    logs_dir = data_dir / "logs"
    truncated = 0
    if logs_dir.is_dir():
        for lf in logs_dir.glob("*.log*"):
            try:
                lf.write_text("", encoding="utf-8")
                truncated += 1
            except OSError:
                pass
    with request.app.state.session_factory.begin() as s:
        a = s.execute(delete(ActivityLog)).rowcount or 0
        b = s.execute(delete(ExportAuditLog)).rowcount or 0
        c = s.execute(delete(NotificationRow)).rowcount or 0
    return {"log_files_truncated": truncated, "db_log_rows_deleted": int(a + b + c)}


@router.delete("/privacy/everything")
def delete_everything(body: DeleteEverythingRequest, request: Request) -> dict[str, Any]:
    """Wipe all derived data, reports, logs, credentials, and VACUUM SQLite. User originals stay untouched."""
    if body.confirm.strip().upper() != "DELETE EVERYTHING":
        raise HTTPException(400, "Confirmation phrase must be 'DELETE EVERYTHING'.")

    data_dir = request.app.state.settings.data_dir
    with request.app.state.session_factory.begin() as s:
        app_cfg = load_settings(s)
        active_reports_dir = resolve_reports_dir(data_dir, app_cfg.reports_output_dir)
        for model in (
            KpiRecord,
            CleaningLogEntry,
            DataQualityIssueRow,
            MappingReviewRow,
            MappingProfile,
            ImportedFile,
            ReportHistory,
            WatchedFile,
            WatchedFolder,
            GmailDownload,
            AutomationRunItem,
            AutomationRun,
            AutomationRecipeVersion,
            AutomationRecipe,
            AutomationException,
            NotificationRow,
            ExportApproval,
            ExportProfile,
            ExportAuditLog,
            ActivityLog,
        ):
            s.execute(delete(model))

    # Clear all derived directories inside app-data & the reports folder (never touches user's original folders!)
    files_removed = 0
    for sub in ("reports", "gmail_attachments", "bi_exports", "storage", "tmp", "updates"):
        files_removed += _clear_dir_contents(data_dir / sub)
    if active_reports_dir.resolve() != (data_dir / "reports").resolve():
        files_removed += _clear_dir_contents(active_reports_dir)
    log_files_cleared = 0
    logs_dir = data_dir / "logs"
    if logs_dir.is_dir():
        for lf in logs_dir.glob("*.log*"):
            try:
                lf.write_text("", encoding="utf-8")
                log_files_cleared += 1
            except OSError:
                pass

    # Clear local OAuth / IMAP credentials from OS keyring
    if hasattr(request.app.state, "gmail_store"):
        request.app.state.gmail_store.clear_all()
    if hasattr(request.app.state, "ms365_source"):
        request.app.state.ms365_source.clear_all()
    if hasattr(request.app.state, "imap_source"):
        request.app.state.imap_source.clear_all()
    if hasattr(request.app.state, "export_google_store"):
        request.app.state.export_google_store.clear_all()

    # Reclaim deleted pages in SQLite so scrubbed data does not linger on disk
    with request.app.state.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("VACUUM")

    return {
        "deleted": True,
        "status": "deleted",
        "files_removed": files_removed,
        "log_files_cleared": log_files_cleared,
    }


def _scrub_diagnostic_text(text: str, *, extra_redact: list[str] | None = None) -> str:
    """Strip secrets, bearer tokens, emails, OS usernames in paths, and any known employee names."""
    import re

    out = text
    out = re.sub(r"Bearer\s+[A-Za-z0-9._\-]+", "Bearer [REDACTED]", out, flags=re.IGNORECASE)
    out = re.sub(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", "[REDACTED_EMAIL]", out)
    out = re.sub(r"([A-Za-z]:\\Users\\)[^\\\s\"']+", r"\1<USER>", out)
    out = re.sub(r"(/home/)[^/\s\"']+", r"\1<USER>", out)
    out = re.sub(r"(/Users/)[^/\s\"']+", r"\1<USER>", out)
    for token in extra_redact or []:
        t = token.strip()
        if len(t) >= 3:
            out = out.replace(t, "[REDACTED]")
    return out


@router.get("/privacy/diagnostics")
def export_diagnostic_bundle(request: Request) -> dict[str, Any]:
    """Return a supportability diagnostic JSON bundle with all employee data and secrets stripped."""
    import platform
    import sys

    from app import __version__
    from app.database.migrations import LATEST_VERSION
    from app.importers.common import ParseContext
    from app.importers.ocr import find_tesseract
    from app.scheduler.os_service import is_os_service_installed

    settings = request.app.state.settings
    data_dir = settings.data_dir
    logs_dir = data_dir / "logs"

    with request.app.state.session_factory() as s:
        app_cfg = load_settings(s)
        emp_names = [
            str(n)
            for n in s.scalars(select(KpiRecord.employee_name).distinct().limit(5000)).all()
            if n and str(n).strip()
        ]

    extra_redact = [settings.api_token, *emp_names]

    def _tail_log(filename: str, max_lines: int = 400) -> list[str]:
        p = logs_dir / filename
        if not p.is_file():
            return []
        try:
            lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()[-max_lines:]
            return [_scrub_diagnostic_text(ln, extra_redact=extra_redact) for ln in lines]
        except OSError:
            return []

    disk_free_mb = 0
    try:
        disk_free_mb = int(shutil.disk_usage(data_dir).free // (1024 * 1024))
    except OSError:
        pass

    return {
        "app": "INTEK-PI",
        "version": __version__,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python_version": platform.python_version(),
        "frozen_sidecar": bool(getattr(sys, "frozen", False)),
        "schema_version": LATEST_VERSION,
        "offline_mode": app_cfg.offline_mode,
        "no_retention_mode": app_cfg.no_retention_mode,
        "permissions_hardened": bool(getattr(request.app.state, "permissions_hardened", False)),
        "tesseract_available": bool(find_tesseract()),
        "worker_service_installed": is_os_service_installed(),
        "disk_free_mb": disk_free_mb,
        "logs": {
            "backend": _tail_log("backend.log"),
            "shell": _tail_log("shell.log"),
        },
    }
