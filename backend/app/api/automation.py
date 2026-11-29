"""Automation API (M7): versioned recipes, Run now/Dry run, run history, Exceptions inbox,
notifications, worker health/OS service control, and guided Recipe Wizard.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.processing import ensure_default_formulas
from app.api.reports import ensure_default_template
from app.core.app_settings import load_settings, log_activity, now_iso
from app.core.network import EgressBlocked
from app.database.models import (
    AutomationException,
    AutomationRecipe,
    AutomationRecipeVersion,
    AutomationRun,
    MappingProfile,
    NotificationRow,
    WorkerHeartbeat,
)
from app.importers.service import parse_file
from app.integrations.gmail.credentials import GmailAuthError
from app.integrations.gmail.service import AttachmentTarget, GmailSearchParams
from app.processors.mapping import CANONICAL_FIELDS, detect_table_mapping
from app.processors.pipeline import ApprovedProfile, TableInput, run_pipeline
from app.scheduler.orchestrator import run_recipe
from app.scheduler.os_service import install_os_service, is_os_service_installed, uninstall_os_service

router = APIRouter()


class RecipeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=140)
    enabled: bool = True
    sources: dict[str, Any] = Field(default_factory=dict)
    processing: dict[str, Any] = Field(default_factory=lambda: {"validation_policy": "continue_flagged"})
    outputs: dict[str, Any] = Field(
        default_factory=lambda: {"formats": ["xlsx", "csv", "pdf", "html"], "template_id": None, "folder_pattern": "{date}", "retention_days": 90}
    )
    exports: dict[str, Any] = Field(default_factory=lambda: {"profiles": []})
    triggers: dict[str, Any] = Field(
        default_factory=lambda: {
            "schedule_kind": "daily",
            "time_hhmm": "08:00",
            "day_of_week": "mon",
            "day_of_month": 1,
            "cron_expr": "",
            "timezone": "UTC",
            "poll_email_minutes": 15,
            "watch_folders": True,
        }
    )
    notifications: dict[str, Any] = Field(
        default_factory=lambda: {"os_notify": True, "failure_alerts": True, "digest": False, "staleness_hours": 36}
    )


class RecipeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=140)
    enabled: bool | None = None
    clear_pause: bool = False
    sources: dict[str, Any] | None = None
    processing: dict[str, Any] | None = None
    outputs: dict[str, Any] | None = None
    exports: dict[str, Any] | None = None
    triggers: dict[str, Any] | None = None
    notifications: dict[str, Any] | None = None


class RecipeOut(BaseModel):
    id: int
    name: str
    version: int
    enabled: bool
    paused_reason: str | None
    sources: dict[str, Any]
    processing: dict[str, Any]
    outputs: dict[str, Any]
    exports: dict[str, Any]
    triggers: dict[str, Any]
    notifications: dict[str, Any]
    last_run_at: str | None
    last_success_at: str | None
    created_at: str
    updated_at: str


class RunRequest(BaseModel):
    dry_run: bool = False


class RunOut(BaseModel):
    id: int
    recipe_id: int
    recipe_name: str
    recipe_version: int
    trigger_type: str
    dry_run: bool
    status: str
    current_stage: str
    stages: dict[str, Any]
    file_outcomes: list[dict[str, Any]]
    outputs: list[dict[str, Any]]
    export_results: list[dict[str, Any]]
    logs: list[str]
    files_seen: int
    files_processed: int
    files_quarantined: int
    files_failed: int
    records_computed: int
    error_message: str | None
    started_at: str
    finished_at: str | None
    duration_ms: int


class ExceptionOut(BaseModel):
    id: int
    recipe_id: int | None
    run_id: int | None
    kind: str
    severity: str
    status: str
    source_file: str | None
    layout_key: str | None
    import_id: int | None
    review_id: int | None
    title: str
    reason: str
    action_hint: str
    created_at: str
    resolved_at: str | None


class ResolveExceptionRequest(BaseModel):
    status: Literal["resolved", "dismissed"] = "resolved"


class NotificationOut(BaseModel):
    id: int
    kind: str
    severity: str
    title: str
    message: str
    action_route: str | None
    recipe_id: int | None
    run_id: int | None
    read: bool
    created_at: str


class WorkerHealthOut(BaseModel):
    status: str
    pid: int | None
    started_at: str | None
    last_heartbeat_at: str | None
    active_jobs: int
    scheduled_jobs: list[dict[str, Any]]
    disk_free_mb: int
    os_service_installed: bool


class WizardDiscoverRequest(BaseModel):
    senders: list[str] = Field(default_factory=list)
    subject_keywords: str | None = None
    attachment_types: list[str] = Field(default_factory=lambda: ["csv", "xlsx", "xls", "pdf"])
    filename_pattern: str | None = None
    lookback_days: int = Field(default=60, ge=1, le=365)


class WizardApprovedMapping(BaseModel):
    layout_key: str
    name: str | None = None
    header_row: int = 0
    headers: list[str]
    mapping: dict[str, str]
    confidences: dict[str, float] = Field(default_factory=dict)


class WizardCompleteRequest(BaseModel):
    name: str | None = None
    senders: list[str] = Field(default_factory=list)
    subject_keywords: str | None = None
    attachment_types: list[str] = Field(default_factory=lambda: ["csv", "xlsx", "xls", "pdf"])
    filename_pattern: str | None = None
    timezone: str = "UTC"
    approved_mappings: list[WizardApprovedMapping] = Field(default_factory=list)
    register_worker: bool = True


def _recipe_out(r: AutomationRecipe) -> RecipeOut:
    return RecipeOut(
        id=r.id,
        name=r.name,
        version=r.version,
        enabled=bool(r.enabled),
        paused_reason=r.paused_reason,
        sources=json.loads(r.sources_json),
        processing=json.loads(r.processing_json),
        outputs=json.loads(r.outputs_json),
        exports=json.loads(r.exports_json),
        triggers=json.loads(r.triggers_json),
        notifications=json.loads(r.notifications_json),
        last_run_at=r.last_run_at,
        last_success_at=r.last_success_at,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


def _run_out(r: AutomationRun) -> RunOut:
    return RunOut(
        id=r.id,
        recipe_id=r.recipe_id,
        recipe_name=r.recipe_name,
        recipe_version=r.recipe_version,
        trigger_type=r.trigger_type,
        dry_run=bool(r.dry_run),
        status=r.status,
        current_stage=r.current_stage,
        stages=json.loads(r.stages_json),
        file_outcomes=json.loads(r.file_outcomes_json),
        outputs=json.loads(r.outputs_json),
        export_results=json.loads(r.export_results_json),
        logs=json.loads(r.logs_json),
        files_seen=r.files_seen,
        files_processed=r.files_processed,
        files_quarantined=r.files_quarantined,
        files_failed=r.files_failed,
        records_computed=r.records_computed,
        error_message=r.error_message,
        started_at=r.started_at,
        finished_at=r.finished_at,
        duration_ms=r.duration_ms,
    )


def _exc_out(e: AutomationException) -> ExceptionOut:
    return ExceptionOut(
        id=e.id,
        recipe_id=e.recipe_id,
        run_id=e.run_id,
        kind=e.kind,
        severity=e.severity,
        status=e.status,
        source_file=e.source_file,
        layout_key=e.layout_key,
        import_id=e.import_id,
        review_id=e.review_id,
        title=e.title,
        reason=e.reason,
        action_hint=e.action_hint,
        created_at=e.created_at,
        resolved_at=e.resolved_at,
    )


def _notif_out(n: NotificationRow) -> NotificationOut:
    return NotificationOut(
        id=n.id,
        kind=n.kind,
        severity=n.severity,
        title=n.title,
        message=n.message,
        action_route=n.action_route,
        recipe_id=n.recipe_id,
        run_id=n.run_id,
        read=bool(n.read),
        created_at=n.created_at,
    )


def _snapshot_recipe(session: Session, r: AutomationRecipe) -> None:
    session.add(
        AutomationRecipeVersion(
            recipe_id=r.id,
            version=r.version,
            snapshot_json=json.dumps(_recipe_out(r).model_dump()),
            created_at=now_iso(),
        )
    )


@router.get("/automation/recipes", response_model=list[RecipeOut])
def list_recipes(request: Request) -> list[RecipeOut]:
    with request.app.state.session_factory() as s:
        rows = s.scalars(select(AutomationRecipe).order_by(AutomationRecipe.id)).all()
        return [_recipe_out(r) for r in rows]


@router.post("/automation/recipes", response_model=RecipeOut)
def create_recipe(body: RecipeCreate, request: Request) -> RecipeOut:
    ts = now_iso()
    with request.app.state.session_factory.begin() as s:
        r = AutomationRecipe(
            name=body.name.strip(),
            version=1,
            enabled=1 if body.enabled else 0,
            paused_reason=None,
            sources_json=json.dumps(body.sources),
            processing_json=json.dumps(body.processing),
            outputs_json=json.dumps(body.outputs),
            exports_json=json.dumps(body.exports),
            triggers_json=json.dumps(body.triggers),
            notifications_json=json.dumps(body.notifications),
            created_at=ts,
            updated_at=ts,
        )
        s.add(r)
        s.flush()
        _snapshot_recipe(s, r)
        log_activity(s, "automation", f"Created automation recipe '{r.name}' (v1)")
        return _recipe_out(r)


@router.patch("/automation/recipes/{recipe_id}", response_model=RecipeOut)
def update_recipe(recipe_id: int, body: RecipeUpdate, request: Request) -> RecipeOut:
    with request.app.state.session_factory.begin() as s:
        r = s.get(AutomationRecipe, recipe_id)
        if r is None:
            raise HTTPException(404, "Automation recipe not found.")
        config_changed = False
        if body.name is not None and body.name.strip() != r.name:
            r.name = body.name.strip()
            config_changed = True
        if body.sources is not None:
            r.sources_json = json.dumps(body.sources)
            config_changed = True
        if body.processing is not None:
            r.processing_json = json.dumps(body.processing)
            config_changed = True
        if body.outputs is not None:
            r.outputs_json = json.dumps(body.outputs)
            config_changed = True
        if body.exports is not None:
            r.exports_json = json.dumps(body.exports)
            config_changed = True
        if body.triggers is not None:
            r.triggers_json = json.dumps(body.triggers)
            config_changed = True
        if body.notifications is not None:
            r.notifications_json = json.dumps(body.notifications)
            config_changed = True
        if body.enabled is not None:
            r.enabled = 1 if body.enabled else 0
        if body.clear_pause:
            r.paused_reason = None
        if config_changed:
            r.version += 1
            _snapshot_recipe(s, r)
        r.updated_at = now_iso()
        log_activity(s, "automation", f"Updated automation recipe '{r.name}' (v{r.version})")
        return _recipe_out(r)


@router.delete("/automation/recipes/{recipe_id}", status_code=204)
def delete_recipe(recipe_id: int, request: Request) -> None:
    with request.app.state.session_factory.begin() as s:
        r = s.get(AutomationRecipe, recipe_id)
        if r is None:
            raise HTTPException(404, "Automation recipe not found.")
        s.execute(delete(AutomationRecipeVersion).where(AutomationRecipeVersion.recipe_id == recipe_id))
        s.delete(r)
        log_activity(s, "automation", "Deleted an automation recipe")


@router.get("/automation/recipes/{recipe_id}/versions")
def list_recipe_versions(recipe_id: int, request: Request) -> list[dict[str, Any]]:
    with request.app.state.session_factory() as s:
        rows = s.scalars(
            select(AutomationRecipeVersion)
            .where(AutomationRecipeVersion.recipe_id == recipe_id)
            .order_by(AutomationRecipeVersion.version.desc())
        ).all()
        return [{"version": v.version, "created_at": v.created_at, "snapshot": json.loads(v.snapshot_json)} for v in rows]


@router.post("/automation/recipes/{recipe_id}/run", response_model=RunOut)
def trigger_recipe_run(recipe_id: int, body: RunRequest, request: Request) -> RunOut:
    with request.app.state.session_factory() as s:
        if s.get(AutomationRecipe, recipe_id) is None:
            raise HTTPException(404, "Automation recipe not found.")
    run_id = run_recipe(
        request.app.state.session_factory,
        request.app.state.settings.data_dir,
        recipe_id,
        trigger_type="dry_run" if body.dry_run else "manual",
        dry_run=body.dry_run,
        gmail_service=request.app.state.gmail_service,
        export_registry=request.app.state.export_registry,
    )
    with request.app.state.session_factory() as s:
        run = s.get(AutomationRun, run_id)
        assert run is not None
        return _run_out(run)


@router.get("/automation/runs", response_model=list[RunOut])
def list_runs(request: Request, recipe_id: int | None = None, limit: int = 100) -> list[RunOut]:
    limit = max(1, min(limit, 500))
    with request.app.state.session_factory() as s:
        stmt = select(AutomationRun).order_by(AutomationRun.id.desc())
        if recipe_id is not None:
            stmt = stmt.where(AutomationRun.recipe_id == recipe_id)
        rows = s.scalars(stmt.limit(limit)).all()
        return [_run_out(r) for r in rows]


@router.get("/automation/runs/{run_id}", response_model=RunOut)
def get_run(run_id: int, request: Request) -> RunOut:
    with request.app.state.session_factory() as s:
        run = s.get(AutomationRun, run_id)
        if run is None:
            raise HTTPException(404, "Automation run not found.")
        return _run_out(run)


@router.get("/automation/exceptions", response_model=list[ExceptionOut])
def list_exceptions(request: Request, status: str | None = "open") -> list[ExceptionOut]:
    with request.app.state.session_factory() as s:
        stmt = select(AutomationException).order_by(AutomationException.id.desc())
        if status and status != "all":
            stmt = stmt.where(AutomationException.status == status)
        rows = s.scalars(stmt.limit(200)).all()
        return [_exc_out(e) for e in rows]


@router.post("/automation/exceptions/{exc_id}/resolve", response_model=ExceptionOut)
def resolve_exception(exc_id: int, body: ResolveExceptionRequest, request: Request) -> ExceptionOut:
    with request.app.state.session_factory.begin() as s:
        e = s.get(AutomationException, exc_id)
        if e is None:
            raise HTTPException(404, "Exception record not found.")
        e.status = body.status
        e.resolved_at = now_iso()
        return _exc_out(e)


@router.get("/automation/notifications", response_model=list[NotificationOut])
def list_notifications(request: Request, limit: int = 50) -> list[NotificationOut]:
    with request.app.state.session_factory() as s:
        rows = s.scalars(select(NotificationRow).order_by(NotificationRow.id.desc()).limit(limit)).all()
        return [_notif_out(n) for n in rows]


@router.post("/automation/notifications/{notif_id}/read", response_model=NotificationOut)
def mark_notification_read(notif_id: int, request: Request) -> NotificationOut:
    with request.app.state.session_factory.begin() as s:
        n = s.get(NotificationRow, notif_id)
        if n is None:
            raise HTTPException(404, "Notification not found.")
        n.read = 1
        return _notif_out(n)


@router.post("/automation/notifications/read-all")
def mark_all_notifications_read(request: Request) -> dict[str, int]:
    with request.app.state.session_factory.begin() as s:
        rows = s.scalars(select(NotificationRow).where(NotificationRow.read == 0)).all()
        for n in rows:
            n.read = 1
        return {"marked": len(rows)}


@router.get("/automation/worker", response_model=WorkerHealthOut)
def get_worker_health(request: Request) -> WorkerHealthOut:
    data_dir = request.app.state.settings.data_dir
    free_mb = int(shutil.disk_usage(str(data_dir)).free // (1024 * 1024))
    with request.app.state.session_factory() as s:
        hb = s.get(WorkerHeartbeat, "primary")
    if hb is None:
        return WorkerHealthOut(
            status="not_started",
            pid=None,
            started_at=None,
            last_heartbeat_at=None,
            active_jobs=0,
            scheduled_jobs=[],
            disk_free_mb=free_mb,
            os_service_installed=is_os_service_installed(),
        )
    return WorkerHealthOut(
        status=hb.status,
        pid=hb.pid,
        started_at=hb.started_at,
        last_heartbeat_at=hb.last_heartbeat_at,
        active_jobs=hb.active_jobs,
        scheduled_jobs=json.loads(hb.scheduled_jobs_json),
        disk_free_mb=hb.disk_free_mb or free_mb,
        os_service_installed=is_os_service_installed(),
    )


@router.post("/automation/worker/install-service")
def api_install_os_service(request: Request) -> dict[str, Any]:
    ok, msg = install_os_service(request.app.state.settings.data_dir)
    if not ok:
        raise HTTPException(500, msg)
    with request.app.state.session_factory.begin() as s:
        hb = s.get(WorkerHeartbeat, "primary")
        if hb is not None:
            hb.os_service_installed = 1
        log_activity(s, "automation", "Registered always-on background worker at login")
    return {"installed": True, "message": msg}


@router.post("/automation/worker/uninstall-service")
def api_uninstall_os_service(request: Request) -> dict[str, Any]:
    ok, msg = uninstall_os_service()
    if not ok:
        raise HTTPException(500, msg)
    with request.app.state.session_factory.begin() as s:
        hb = s.get(WorkerHeartbeat, "primary")
        if hb is not None:
            hb.os_service_installed = 0
        log_activity(s, "automation", "Unregistered always-on background worker")
    return {"installed": False, "message": msg}


# ── Guided Recipe Wizard (M7 #10) ────────────────────────────────────────────
@router.post("/automation/wizard/discover")
def wizard_discover_samples(body: WizardDiscoverRequest, request: Request) -> dict[str, Any]:
    """Search Gmail for the user's sender/file criteria, download the latest matching attachment(s),
    parse them, detect layouts & column mappings, and return a live KPI preview.
    """
    with request.app.state.session_factory() as s:
        offline_mode = load_settings(s).offline_mode
        formulas = [f for f in ensure_default_formulas(s) if f.enabled]

    allowed_exts = {e.lower().lstrip(".") for e in body.attachment_types if e}
    senders = [s.strip() for s in body.senders if s and s.strip()]
    targets: list[AttachmentTarget] = []

    try:
        for sender_addr in senders or [None]:
            params = GmailSearchParams(
                sender=sender_addr,
                subject=body.subject_keywords or None,
                has_attachment=True,
                filename=body.filename_pattern or None,
            )
            res = request.app.state.gmail_service.search(params, offline_mode=offline_mode, max_results=10)
            for msg in res.messages:
                for att in msg.attachments:
                    if not att.supported:
                        continue
                    ext = Path(att.filename).suffix.lower().lstrip(".")
                    if allowed_exts and ext not in allowed_exts:
                        continue
                    targets.append(
                        AttachmentTarget(
                            message_id=msg.message_id,
                            attachment_id=att.attachment_id,
                            filename=att.filename,
                            mime_type=att.mime_type,
                            size_bytes=att.size_bytes,
                            thread_id=msg.thread_id,
                            sender=msg.sender,
                            subject=msg.subject,
                            received_at=msg.received_at,
                        )
                    )
                    if len(targets) >= 3:
                        break
                if len(targets) >= 3:
                    break
    except EgressBlocked as exc:
        raise HTTPException(403, str(exc)) from exc
    except GmailAuthError as exc:
        raise HTTPException(401, exc.message) from exc

    if not targets:
        return {"samples": [], "message": "No matching Gmail attachments found for those sender/file filters."}

    data_dir = request.app.state.settings.data_dir
    tmp_root = data_dir / "tmp"
    samples_out: list[dict[str, Any]] = []

    with request.app.state.session_factory.begin() as s:
        dl_rows = request.app.state.gmail_service.fetch_attachments(
            targets, s, data_dir, offline_mode=offline_mode, auto_ingest=False
        )
        for dl in dl_rows:
            if not dl.local_path or not Path(dl.local_path).is_file():
                continue
            parsed = parse_file(Path(dl.local_path), tmp_root=tmp_root)
            for tbl in parsed.tables:
                prop = detect_table_mapping(tbl)
                if not prop.is_kpi_table:
                    continue
                preview_prof = {prop.layout_key: ApprovedProfile(prop.layout_key, prop.header_row, dict(prop.mapping))}
                pipe_preview = run_pipeline(
                    [TableInput(import_id=0, source_file=dl.filename, table=tbl)],
                    preview_prof,
                    formulas=formulas,
                )
                kpi_preview = [
                    {
                        "employee_name": r.employee_name or r.employee_id,
                        "department": r.department,
                        "kpi_name": r.kpi_name,
                        "target": r.target,
                        "actual": r.actual,
                        "achievement_pct": (r.kpi_values.get("achievement_pct") or {}).get("value"),
                    }
                    for r in pipe_preview.records[:5]
                ]
                samples_out.append(
                    {
                        "message_id": dl.message_id,
                        "filename": dl.filename,
                        "table_name": tbl.name,
                        "layout_key": prop.layout_key,
                        "header_row": prop.header_row,
                        "headers": list(prop.headers),
                        "suggested_mapping": dict(prop.mapping),
                        "confidences": dict(prop.confidences),
                        "overall_confidence": prop.min_confidence,
                        "sample_rows": tbl.rows[prop.header_row + 1 : prop.header_row + 6],
                        "kpi_preview": kpi_preview,
                    }
                )

    return {"samples": samples_out, "canonical_fields": list(CANONICAL_FIELDS)}


@router.post("/automation/wizard/complete")
def wizard_complete(body: WizardCompleteRequest, request: Request) -> dict[str, Any]:
    """Save confirmed mapping profiles, ensure default template, create daily recipe, and register worker."""
    ts = now_iso()
    senders = [s.strip() for s in body.senders if s and s.strip()]
    recipe_name = (body.name or (f"Gmail KPI ({senders[0]})" if senders else "Automated Gmail KPI")).strip()

    with request.app.state.session_factory.begin() as s:
        # 1. Save approved mapping profiles
        for am in body.approved_mappings:
            cleaned = {str(k): v for k, v in am.mapping.items() if v in CANONICAL_FIELDS}
            if not cleaned:
                continue
            prof = s.scalar(select(MappingProfile).where(MappingProfile.layout_key == am.layout_key))
            if prof is None:
                s.add(
                    MappingProfile(
                        layout_key=am.layout_key,
                        name=am.name or f"{recipe_name} layout",
                        header_row=am.header_row,
                        headers_json=json.dumps(am.headers),
                        mapping_json=json.dumps(cleaned),
                        confidence_json=json.dumps(am.confidences),
                        approved=1,
                        created_at=ts,
                        updated_at=ts,
                    )
                )
            else:
                prof.header_row = am.header_row
                prof.mapping_json = json.dumps(cleaned)
                prof.approved = 1
                prof.updated_at = ts

        # 2. Ensure default report template exists
        tpl = ensure_default_template(s)

        # 3. Create the recipe with sensible daily defaults in user's timezone
        r = AutomationRecipe(
            name=recipe_name,
            version=1,
            enabled=1,
            paused_reason=None,
            sources_json=json.dumps(
                {
                    "gmail": {
                        "enabled": True,
                        "senders": senders,
                        "subject_keywords": body.subject_keywords or "",
                        "attachment_types": body.attachment_types,
                        "filename_pattern": body.filename_pattern or "",
                        "lookback_days": 30,
                    },
                    "watched_folder_ids": [],
                }
            ),
            processing_json=json.dumps({"validation_policy": "continue_flagged", "auto_accept_threshold": None}),
            outputs_json=json.dumps(
                {"formats": ["xlsx", "csv", "pdf", "html"], "template_id": tpl.id, "folder_pattern": "{date}", "retention_days": 90}
            ),
            exports_json=json.dumps({"profiles": []}),
            triggers_json=json.dumps(
                {
                    "schedule_kind": "daily",
                    "time_hhmm": "08:00",
                    "timezone": body.timezone or "UTC",
                    "poll_email_minutes": 15,
                    "watch_folders": False,
                }
            ),
            notifications_json=json.dumps({"os_notify": True, "failure_alerts": True, "digest": True, "staleness_hours": 36}),
            created_at=ts,
            updated_at=ts,
        )
        s.add(r)
        s.flush()
        _snapshot_recipe(s, r)
        recipe_out = _recipe_out(r)
        log_activity(s, "automation", f"Completed setup wizard for recipe '{r.name}'")

    worker_msg = "Background worker registration skipped."
    worker_ok = False
    if body.register_worker:
        worker_ok, worker_msg = install_os_service(request.app.state.settings.data_dir)

    return {"recipe": recipe_out.model_dump(), "worker_registered": worker_ok, "worker_message": worker_msg}


def count_enabled_recipes(session: Session) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(AutomationRecipe)
            .where(AutomationRecipe.enabled == 1, AutomationRecipe.paused_reason.is_(None))
        )
        or 0
    )
