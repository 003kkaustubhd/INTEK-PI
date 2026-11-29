"""Privacy, storage inventory, retention, and delete-everything API (M8B)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import delete, func, select

from app.core.app_settings import log_activity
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

    reports_bytes, reports_files = _dir_stats(data_dir / "reports")
    logs_bytes, _ = _dir_stats(data_dir / "logs")
    att_bytes, att_files = _dir_stats(data_dir / "gmail_attachments")
    bi_bytes, _ = _dir_stats(data_dir / "bi_exports")

    with request.app.state.session_factory() as s:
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
        "reports_dir": str(data_dir / "reports"),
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
    """Delete all generated reports on disk inside `<app_data>/reports` and clear report history."""
    data_dir = request.app.state.settings.data_dir
    files_removed = _clear_dir_contents(data_dir / "reports")
    with request.app.state.session_factory.begin() as s:
        rows_removed = s.execute(delete(ReportHistory)).rowcount or 0
        log_activity(s, "privacy", "Deleted all generated reports")
    return {"files_removed": files_removed, "history_rows_removed": int(rows_removed)}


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

    # Clear all derived directories inside app-data (never touches user's original folders!)
    files_removed = 0
    for sub in ("reports", "gmail_attachments", "bi_exports", "storage", "tmp"):
        files_removed += _clear_dir_contents(data_dir / sub)
    log_files_cleared = 0
    logs_dir = data_dir / "logs"
    if logs_dir.is_dir():
        for lf in logs_dir.glob("*.log*"):
            try:
                lf.write_text("", encoding="utf-8")
                log_files_cleared += 1
            except OSError:
                pass

    # Clear local OAuth credentials from OS keyring
    if hasattr(request.app.state, "gmail_store"):
        request.app.state.gmail_store.clear_all()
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
