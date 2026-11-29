"""Default destination registry factory and approval/audit helper service (M8A)."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.app_settings import log_activity, now_iso
from app.core.network import EgressBlocked
from app.database.models import (
    AutomationException,
    DataQualityIssueRow,
    ExportApproval,
    ExportAuditLog,
    ExportProfile,
    KpiRecord,
)
from app.exporters.base import DestinationRegistry, ExportPreview, ExportResult
from app.exporters.bigquery import BigQueryDestination
from app.exporters.files import LocalFilesDestination
from app.exporters.google_auth import GoogleExportCredentialStore
from app.exporters.google_sheets import GoogleSheetsDestination
from app.exporters.looker_studio import LookerStudioDestination
from app.reporting.data import build_report_dataset, issue_inputs_from_orm, record_inputs_from_orm
from app.scheduler.notifications import push_notification


def create_default_registry(google_store: GoogleExportCredentialStore) -> DestinationRegistry:
    reg = DestinationRegistry()
    # Local (no internet)
    reg.register(LocalFilesDestination())
    reg.register(LocalSqliteDestination())
    # Cloud (needs approval)
    sheets = GoogleSheetsDestination(google_store)
    bq = BigQueryDestination(google_store)
    reg.register(LookerStudioDestination(sheets, bq))
    reg.register(sheets)
    reg.register(bq)
    return reg


# Avoid circular import by importing LocalSqliteDestination here
from app.exporters.local_db import LocalSqliteDestination  # noqa: E402


def load_current_dataset(session: Session):
    rec_rows = session.scalars(select(KpiRecord).order_by(KpiRecord.id)).all()
    if not rec_rows:
        return None
    iss_rows = session.scalars(select(DataQualityIssueRow).order_by(DataQualityIssueRow.id)).all()
    return build_report_dataset(record_inputs_from_orm(rec_rows), issue_inputs_from_orm(iss_rows))


def expire_stale_approvals(session: Session, *, now: datetime | None = None) -> int:
    ref = (now or datetime.now(UTC)).isoformat()
    pending = session.scalars(
        select(ExportApproval).where(
            ExportApproval.status == "awaiting_approval",
            ExportApproval.expires_at < ref,
        )
    ).all()
    for row in pending:
        row.status = "expired"
        row.decided_at = ref
    return len(pending)


def write_audit(
    session: Session,
    *,
    action: str,
    destination_id: str,
    profile_id: int | None,
    profile_name: str,
    fields: list[str],
    row_count: int,
    payload_hash: str | None,
    status: str,
    remote_id: str | None = None,
    remote_url: str | None = None,
    error_message: str | None = None,
) -> ExportAuditLog:
    row = ExportAuditLog(
        ts=now_iso(),
        action=action,
        destination_id=destination_id,
        profile_id=profile_id,
        profile_name=profile_name,
        fields_json=json.dumps(fields),
        row_count=row_count,
        payload_hash=payload_hash,
        status=status,
        remote_id=remote_id,
        remote_url=remote_url,
        error_message=error_message,
    )
    session.add(row)
    session.flush()
    return row


def queue_or_execute_profile_export(
    session: Session,
    registry: DestinationRegistry,
    profile: ExportProfile,
    *,
    data_dir: Path,
    offline_mode: bool,
    run_id: int | None = None,
) -> dict[str, Any]:
    """Used by both M7 scheduled runs and manual profile execution.

    - Local destinations write immediately (no approval required).
    - Cloud destinations NEVER publish while Offline mode is ON.
    - Cloud destinations park in the 'awaiting_approval' queue (superseding any older pending
      request for the same profile) unless the optional per-profile `auto_approve` is explicitly ON.
    """
    dest = registry.get(profile.destination_id)
    if dest is None:
        return {"profile": profile.name, "destination_id": profile.destination_id, "status": "failed", "error": "Unknown destination."}

    if dest.meta.requires_internet and offline_mode:
        write_audit(
            session, action="export", destination_id=dest.meta.id, profile_id=profile.id,
            profile_name=profile.name, fields=[], row_count=0, payload_hash=None,
            status="blocked_offline", error_message="Offline mode is ON.",
        )
        return {"profile": profile.name, "destination_id": dest.meta.id, "status": "blocked_offline"}

    ds = load_current_dataset(session)
    if ds is None:
        return {"profile": profile.name, "destination_id": dest.meta.id, "status": "skipped_no_data"}

    cfg = json.loads(profile.config_json)
    tables = json.loads(profile.tables_json)
    excluded = json.loads(profile.excluded_fields_json)
    preview: ExportPreview = dest.preview(
        ds, cfg, table_names=tables, excluded_fields=excluded, anonymize_mode=profile.anonymize_mode
    )

    # Local destinations (or explicitly opted-in auto_approve) execute immediately
    if not dest.meta.requires_approval or bool(profile.auto_approve):
        try:
            res: ExportResult = dest.export(
                ds, cfg, data_dir=data_dir, offline_mode=offline_mode,
                table_names=tables, excluded_fields=excluded, anonymize_mode=profile.anonymize_mode,
                existing_remote_id=profile.last_remote_id,
            )
            profile.last_remote_id = res.remote_id or profile.last_remote_id
            profile.last_remote_url = res.remote_url or profile.last_remote_url
            profile.last_exported_at = now_iso()
            write_audit(
                session, action="export", destination_id=dest.meta.id, profile_id=profile.id,
                profile_name=profile.name, fields=preview.fields_included, row_count=res.row_count,
                payload_hash=res.payload_hash, status=res.status, remote_id=res.remote_id,
                remote_url=res.remote_url, error_message=res.error_message,
            )
            log_activity(session, "export", f"Exported to {dest.meta.name} ({res.row_count} rows)")
            return {
                "profile": profile.name,
                "destination_id": dest.meta.id,
                "status": res.status,
                "remote_url": res.remote_url,
                "looker_url": res.looker_url,
                "local_paths": res.local_paths,
            }
        except Exception as exc:
            write_audit(
                session, action="export", destination_id=dest.meta.id, profile_id=profile.id,
                profile_name=profile.name, fields=preview.fields_included, row_count=preview.total_rows,
                payload_hash=preview.payload_hash, status="failed", error_message=str(exc),
            )
            push_notification(
                session, kind="failure", severity="error",
                title=f"Export failed: {profile.name}",
                message=str(exc), action_route="/integrations", run_id=run_id, os_notify=True,
            )
            return {"profile": profile.name, "destination_id": dest.meta.id, "status": "failed", "error": str(exc)}

    # Cloud destination requiring approval: keep ONLY the newest pending request per profile
    expire_stale_approvals(session)
    older_pending = session.scalars(
        select(ExportApproval).where(
            ExportApproval.profile_id == profile.id,
            ExportApproval.status == "awaiting_approval",
        )
    ).all()
    ts = now_iso()
    for old in older_pending:
        old.status = "superseded"
        old.decided_at = ts

    expires_at = (datetime.now(UTC) + timedelta(hours=max(1, profile.approval_expiry_hours))).isoformat()
    req = ExportApproval(
        profile_id=profile.id,
        profile_name=profile.name,
        destination_id=dest.meta.id,
        run_id=run_id,
        status="awaiting_approval",
        payload_hash=preview.payload_hash,
        preview_json=json.dumps(asdict(preview)),
        config_json=profile.config_json,
        tables_json=profile.tables_json,
        excluded_fields_json=profile.excluded_fields_json,
        anonymize_mode=profile.anonymize_mode,
        created_at=ts,
        expires_at=expires_at,
    )
    session.add(req)
    session.flush()

    push_notification(
        session,
        kind="info",
        severity="warning",
        title=f"Export awaiting approval: {profile.name}",
        message=f"{preview.total_rows} rows ready for {dest.meta.name}. Review preview and approve in Integrations.",
        action_route="/integrations",
        run_id=run_id,
        os_notify=True,
    )
    log_activity(session, "export", f"Queued cloud export '{profile.name}' for approval ({preview.total_rows} rows)")
    return {
        "profile": profile.name,
        "destination_id": dest.meta.id,
        "status": "awaiting_approval",
        "approval_id": req.id,
    }
