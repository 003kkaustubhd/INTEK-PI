"""Resumable, idempotent 7-stage automation pipeline orchestrator (M7).

Stages: fetch -> extract -> map -> validate -> compute -> report -> export.
- Every stage persists its status and outputs to SQLite so a crash mid-run resumes cleanly.
- Idempotency key: (recipe_id, recipe_version, item_key) where item_key uses Gmail message_id
  + attachment sha256 or watched-file sha256.
- File isolation: one corrupt or quarantined file never blocks the rest of the run.
- Gmail auth expiry pauses Gmail-dependent recipes and notifies ONCE with a Reconnect action.
- Offline mode skips Gmail-only runs with `skipped_offline` instead of failing silently.
"""

from __future__ import annotations

import json
import logging
import shutil
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.processing import ensure_default_formulas
from app.api.reports import ensure_default_template
from app.core.app_settings import load_settings, log_activity, now_iso
from app.core.network import EgressBlocked
from app.database.models import (
    AutomationException,
    AutomationRecipe,
    AutomationRun,
    AutomationRunItem,
    CleaningLogEntry,
    DataQualityIssueRow,
    ImportedFile,
    KpiRecord,
    MappingProfile,
    MappingReviewRow,
    ReportHistory,
    ReportTemplate,
    WatchedFile,
    WatchedFolder,
)
from app.importers.service import parse_file, sha256_file
from app.importers.watcher import FileStabilityTracker, ingest, scan_folder
from app.integrations.gmail.credentials import GmailAuthError
from app.integrations.gmail.service import AttachmentTarget, GmailSearchParams, GmailService
from app.processors.mapping import detect_table_mapping
from app.processors.pipeline import ApprovedProfile, TableInput, run_pipeline
from app.reporting.csv_export import generate_csv_bundle
from app.reporting.data import ReportConfig, build_report_dataset, issue_inputs_from_orm, record_inputs_from_orm
from app.reporting.excel import generate_excel_workbook
from app.reporting.html_dashboard import generate_standalone_html_dashboard
from app.reporting.pdf_report import generate_pdf_report
from app.analytics.dashboard import build_dashboard_data, records_from_orm
from app.scheduler.notifications import push_notification

log = logging.getLogger("kpi.orchestrator")

STAGES: tuple[str, ...] = ("fetch", "extract", "map", "validate", "compute", "report", "export")
MIN_DISK_FREE_BYTES = 100 * 1024 * 1024  # 100 MB safety floor


def _init_stages() -> dict[str, dict[str, Any]]:
    return {s: {"status": "pending", "started_at": None, "finished_at": None, "summary": None} for s in STAGES}


def _check_disk_space(data_dir: Path, min_free_bytes: int = MIN_DISK_FREE_BYTES) -> int:
    data_dir.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(str(data_dir)).free
    if free < min_free_bytes:
        raise RuntimeError(f"Low disk space ({free // (1024 * 1024)} MB free; need >= {min_free_bytes // (1024 * 1024)} MB).")
    return free


def _pause_gmail_recipes_once(
    session: Session,
    *,
    run_id: int,
    reason: str,
    os_notify: bool = True,
) -> None:
    """Pause all enabled Gmail-dependent recipes and emit at most ONE open auth-expired exception/notification."""
    recipes = session.scalars(select(AutomationRecipe).where(AutomationRecipe.enabled == 1)).all()
    for r in recipes:
        src = json.loads(r.sources_json)
        if (src.get("gmail") or {}).get("enabled"):
            r.paused_reason = "gmail_needs_reauth"
            r.updated_at = now_iso()

    existing_exc = session.scalar(
        select(AutomationException).where(
            AutomationException.kind == "gmail_auth_expired",
            AutomationException.status == "open",
        )
    )
    if existing_exc is None:
        session.add(
            AutomationException(
                recipe_id=None,
                run_id=run_id,
                kind="gmail_auth_expired",
                severity="error",
                status="open",
                title="Gmail access expired or revoked",
                reason=reason,
                action_hint="reconnect_gmail",
                created_at=now_iso(),
            )
        )
        push_notification(
            session,
            kind="auth_expired",
            severity="error",
            title="Gmail connection needs attention",
            message=f"{reason} Gmail recipes are paused until you reconnect.",
            action_route="/email",
            run_id=run_id,
            os_notify=os_notify,
        )


def _record_exception(
    session: Session,
    *,
    recipe_id: int,
    run_id: int,
    kind: str,
    severity: str,
    title: str,
    reason: str,
    action_hint: str = "none",
    source_file: str | None = None,
    layout_key: str | None = None,
    import_id: int | None = None,
    review_id: int | None = None,
) -> AutomationException:
    # Deduplicate open layout quarantine exceptions by layout_key
    if layout_key and kind in ("unseen_layout", "low_confidence_mapping"):
        existing = session.scalar(
            select(AutomationException).where(
                AutomationException.kind == kind,
                AutomationException.layout_key == layout_key,
                AutomationException.status == "open",
            )
        )
        if existing is not None:
            existing.run_id = run_id
            existing.review_id = review_id or existing.review_id
            return existing

    exc = AutomationException(
        recipe_id=recipe_id,
        run_id=run_id,
        kind=kind,
        severity=severity,
        status="open",
        source_file=source_file,
        layout_key=layout_key,
        import_id=import_id,
        review_id=review_id,
        title=title,
        reason=reason,
        action_hint=action_hint,
        created_at=now_iso(),
    )
    session.add(exc)
    session.flush()
    return exc


def run_recipe(
    session_factory: sessionmaker,
    data_dir: Path,
    recipe_id: int,
    *,
    trigger_type: str = "manual",
    dry_run: bool = False,
    resume_run_id: int | None = None,
    gmail_service: GmailService | None = None,
    export_registry: Any | None = None,
    stability_seconds: float = 0.0,
    min_disk_free_bytes: int = MIN_DISK_FREE_BYTES,
    stage_hook: Callable[[str], None] | None = None,
) -> int:
    """Execute (or resume) a recipe through all 7 stages. Returns the AutomationRun id."""
    t_start = time.perf_counter()

    with session_factory.begin() as session:
        recipe = session.get(AutomationRecipe, recipe_id)
        if recipe is None:
            raise ValueError(f"Automation recipe {recipe_id} not found.")
        sources = json.loads(recipe.sources_json)
        processing_cfg = json.loads(recipe.processing_json)
        outputs_cfg = json.loads(recipe.outputs_json)
        exports_cfg = json.loads(recipe.exports_json)
        notif_cfg = json.loads(recipe.notifications_json)
        app_settings = load_settings(session)
        offline_mode = app_settings.offline_mode
        no_retention_mode = app_settings.no_retention_mode
        record_file_hashes = app_settings.record_file_hashes
        record_job_history = app_settings.record_job_history

        if resume_run_id is not None:
            run = session.get(AutomationRun, resume_run_id)
            if run is None:
                raise ValueError(f"Run {resume_run_id} not found.")
            run.status = "running"
            stages = json.loads(run.stages_json)
            file_outcomes = json.loads(run.file_outcomes_json)
            outputs_list = json.loads(run.outputs_json)
            export_results = json.loads(run.export_results_json)
            logs_list = json.loads(run.logs_json)
            logs_list.append(f"[{now_iso()}] Resuming interrupted run from stage '{run.current_stage}'")
        else:
            stages = _init_stages()
            file_outcomes = []
            outputs_list = []
            export_results = []
            logs_list = [f"[{now_iso()}] Started recipe v{recipe.version} (trigger={trigger_type}, dry_run={dry_run})"]
            run = AutomationRun(
                recipe_id=recipe.id,
                recipe_name=recipe.name,
                recipe_version=recipe.version,
                trigger_type=trigger_type,
                dry_run=1 if dry_run else 0,
                status="running",
                current_stage="fetch",
                stages_json=json.dumps(stages),
                file_outcomes_json="[]",
                outputs_json="[]",
                export_results_json="[]",
                logs_json=json.dumps(logs_list),
                started_at=now_iso(),
            )
            session.add(run)
            session.flush()
        run_id = run.id
        recipe_version = recipe.version
        recipe_name = recipe.name

    def _save_progress(stage_name: str, status_override: str | None = None, error_msg: str | None = None) -> None:
        with session_factory.begin() as s:
            r = s.get(AutomationRun, run_id)
            if r is None:
                return
            r.current_stage = stage_name
            r.stages_json = json.dumps(stages)
            r.file_outcomes_json = json.dumps(file_outcomes)
            r.outputs_json = json.dumps(outputs_list)
            r.export_results_json = json.dumps(export_results)
            r.logs_json = json.dumps(logs_list[-200:])
            if status_override:
                r.status = status_override
            if error_msg is not None:
                r.error_message = error_msg
            r.duration_ms = int((time.perf_counter() - t_start) * 1000)

    # Disk space guard
    try:
        _check_disk_space(data_dir, min_disk_free_bytes)
    except RuntimeError as exc:
        logs_list.append(f"[{now_iso()}] Aborted: {exc}")
        with session_factory.begin() as s:
            _record_exception(
                s, recipe_id=recipe_id, run_id=run_id, kind="disk_space_low",
                severity="error", title="Low disk space", reason=str(exc),
            )
            push_notification(
                s, kind="failure", severity="error", title=f"Automation paused: {recipe_name}",
                message=str(exc), action_route="/automation", recipe_id=recipe_id, run_id=run_id,
                os_notify=bool(notif_cfg.get("os_notify", True)),
            )
            r = s.get(AutomationRun, run_id)
            if r:
                r.status = "failed"
                r.error_message = str(exc)
                r.finished_at = now_iso()
                r.logs_json = json.dumps(logs_list)
                r.duration_ms = int((time.perf_counter() - t_start) * 1000)
        return run_id

    gmail_cfg = sources.get("gmail") or {}
    gmail_enabled = bool(gmail_cfg.get("enabled"))
    watched_ids: list[int] = [int(i) for i in (sources.get("watched_folder_ids") or [])]

    # Offline-mode check for Gmail-only recipes
    if offline_mode and gmail_enabled and not watched_ids:
        logs_list.append(f"[{now_iso()}] Skipped: Offline mode is ON and recipe uses Gmail only.")
        with session_factory.begin() as s:
            r = s.get(AutomationRun, run_id)
            if r:
                r.status = "skipped_offline"
                r.error_message = "Offline mode is ON; Gmail recipe skipped."
                r.finished_at = now_iso()
                r.logs_json = json.dumps(logs_list)
                r.duration_ms = int((time.perf_counter() - t_start) * 1000)
            rec = s.get(AutomationRecipe, recipe_id)
            if rec:
                rec.last_run_at = now_iso()
            log_activity(s, "automation", f"Skipped Gmail recipe run (Offline mode ON)")
        return run_id

    fetched_paths: list[dict[str, Any]] = []  # {source_kind, source_ref, path, item_key, sha256}
    extracted_import_ids: list[int] = []
    in_memory_rec_rows: list[KpiRecord] = []
    in_memory_iss_rows: list[DataQualityIssueRow] = []
    quarantined_count = 0
    failed_count = 0
    processed_count = 0
    records_computed = 0

    try:
        # ── STAGE 1: FETCH ────────────────────────────────────────────────────────
        if stages["fetch"]["status"] != "done":
            stages["fetch"]["status"] = "running"
            stages["fetch"]["started_at"] = now_iso()
            _save_progress("fetch")
            if stage_hook:
                stage_hook("fetch")

            # 1a. Gmail source
            if gmail_enabled:
                if offline_mode:
                    logs_list.append(f"[{now_iso()}] Gmail fetch skipped (Offline mode ON); continuing with local sources.")
                elif gmail_service is None:
                    logs_list.append(f"[{now_iso()}] Gmail service unavailable; skipping Gmail fetch.")
                else:
                    senders = [s.strip() for s in (gmail_cfg.get("senders") or []) if s and s.strip()]
                    lookback = int(gmail_cfg.get("lookback_days") or 30)
                    date_from = (datetime.now(UTC) - timedelta(days=lookback)).strftime("%Y-%m-%d") if lookback > 0 else None
                    sender_queries = senders or [None]
                    allowed_exts = {e.lower().lstrip(".") for e in (gmail_cfg.get("attachment_types") or []) if e}
                    fname_pat = (gmail_cfg.get("filename_pattern") or "").strip().lower()

                    try:
                        for sender_addr in sender_queries:
                            params = GmailSearchParams(
                                sender=sender_addr,
                                subject=gmail_cfg.get("subject_keywords") or None,
                                keywords=gmail_cfg.get("keywords") or None,
                                date_from=date_from,
                                has_attachment=True,
                                filename=gmail_cfg.get("filename_pattern") or None,
                                raw_query=f"label:{gmail_cfg['label']}" if gmail_cfg.get("label") else None,
                            )
                            page_tok: str | None = None
                            pages_fetched = 0
                            while pages_fetched < 5:
                                res = gmail_service.search(params, offline_mode=offline_mode, page_token=page_tok, max_results=25)
                                pages_fetched += 1
                                targets: list[AttachmentTarget] = []
                                for msg in res.messages:
                                    for att in msg.attachments:
                                        if not att.supported:
                                            continue
                                        ext = Path(att.filename).suffix.lower().lstrip(".")
                                        if allowed_exts and ext not in allowed_exts:
                                            continue
                                        if fname_pat and fname_pat.replace("*", "") not in att.filename.lower():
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
                                if targets:
                                    with session_factory.begin() as s:
                                        dl_rows = gmail_service.fetch_attachments(
                                            targets, s, data_dir, offline_mode=offline_mode, auto_ingest=False
                                        )
                                        for dl in dl_rows:
                                            if dl.local_path and dl.status in ("downloaded", "imported", "duplicate"):
                                                fetched_paths.append(
                                                    {
                                                        "source_kind": "gmail",
                                                        "source_ref": f"{dl.message_id}:{dl.attachment_id}",
                                                        "path": dl.local_path,
                                                        "item_key": f"gmail:{dl.message_id}:{dl.sha256 or dl.attachment_id}",
                                                        "sha256": dl.sha256,
                                                        "display_name": dl.filename,
                                                    }
                                                )
                                            elif dl.status in ("failed", "rejected"):
                                                failed_count += 1
                                                file_outcomes.append(
                                                    {"file": dl.filename, "status": dl.status, "reason": dl.error_message}
                                                )
                                page_tok = res.next_page_token
                                if not page_tok:
                                    break
                    except (GmailAuthError, EgressBlocked) as exc:
                        if isinstance(exc, GmailAuthError):
                            with session_factory.begin() as s:
                                _pause_gmail_recipes_once(
                                    s, run_id=run_id, reason=exc.message, os_notify=bool(notif_cfg.get("os_notify", True))
                                )
                                r = s.get(AutomationRun, run_id)
                                if r:
                                    r.status = "paused_auth"
                                    r.error_message = exc.message
                                    r.finished_at = now_iso()
                                    r.stages_json = json.dumps(stages)
                                    r.logs_json = json.dumps(logs_list + [f"[{now_iso()}] Paused: {exc.message}"])
                                    r.duration_ms = int((time.perf_counter() - t_start) * 1000)
                            return run_id
                        raise

            # 1b. Watched folders source
            if watched_ids:
                stability = FileStabilityTracker(stability_seconds=stability_seconds)
                with session_factory.begin() as s:
                    for fid in watched_ids:
                        folder = s.get(WatchedFolder, fid)
                        if folder is None or not folder.enabled:
                            continue
                        scan_folder(s, folder, stability)
                        wfiles = s.scalars(
                            select(WatchedFile).where(
                                WatchedFile.folder_id == fid,
                                WatchedFile.ignored == 0,
                                WatchedFile.status.in_(("new", "updated", "processed", "needs_review")),
                            )
                        ).all()
                        for wf in wfiles:
                            if wf.sha256:
                                fetched_paths.append(
                                    {
                                        "source_kind": "watched_folder",
                                        "source_ref": wf.path,
                                        "path": wf.path,
                                        "item_key": f"file:{wf.sha256}",
                                        "sha256": wf.sha256,
                                        "display_name": wf.display_name,
                                        "watched_file_id": wf.id,
                                        "copy_to_storage": bool(folder.copy_to_storage),
                                    }
                                )

            # Idempotency filter against automation_run_items for this (recipe_id, recipe_version)
            deduped_paths: list[dict[str, Any]] = []
            with session_factory() as s:
                already_done = {
                    row.item_key
                    for row in s.scalars(
                        select(AutomationRunItem).where(
                            AutomationRunItem.recipe_id == recipe_id,
                            AutomationRunItem.recipe_version == recipe_version,
                            AutomationRunItem.status == "processed",
                        )
                    ).all()
                }
            for item in fetched_paths:
                if item["item_key"] in already_done and trigger_type != "reprocess":
                    file_outcomes.append(
                        {"file": item["display_name"], "status": "skipped_duplicate", "reason": "Already processed for this recipe version."}
                    )
                    continue
                deduped_paths.append(item)

            stages["fetch"]["status"] = "done"
            stages["fetch"]["finished_at"] = now_iso()
            stages["fetch"]["summary"] = {"fetched": len(fetched_paths), "new_to_process": len(deduped_paths), "items": deduped_paths}
            logs_list.append(f"[{now_iso()}] Stage fetch done: {len(deduped_paths)} item(s) queued ({len(fetched_paths)} seen).")
            _save_progress("extract")
        else:
            deduped_paths = (stages["fetch"].get("summary") or {}).get("items", [])

        # ── STAGE 2: EXTRACT (file-isolated) ──────────────────────────────────────
        if stages["extract"]["status"] != "done":
            stages["extract"]["status"] = "running"
            stages["extract"]["started_at"] = now_iso()
            _save_progress("extract")
            if stage_hook:
                stage_hook("extract")

            with session_factory.begin() as s:
                for item in deduped_paths:
                    wf = s.get(WatchedFile, item["watched_file_id"]) if item.get("watched_file_id") else None
                    out = ingest(
                        item["path"],
                        s,
                        data_dir,
                        watched_file=wf,
                        copy_to_storage=bool(item.get("copy_to_storage", False)),
                    )
                    if out.status == "failed" or out.import_id is None:
                        failed_count += 1
                        file_outcomes.append(
                            {"file": item["display_name"], "status": "failed", "reason": out.error_message or "Extract failed"}
                        )
                        _record_exception(
                            s, recipe_id=recipe_id, run_id=run_id, kind="file_failed", severity="error",
                            title=f"Could not extract {item['display_name']}",
                            reason=out.error_message or "Extraction failed",
                            source_file=item["display_name"],
                        )
                        continue
                    extracted_import_ids.append(out.import_id)
                    item["import_id"] = out.import_id

            # If resuming or reprocessing with no new fetches, include existing imported files that are still queued/active
            if not extracted_import_ids and trigger_type == "reprocess":
                with session_factory() as s:
                    extracted_import_ids = [
                        r.id for r in s.scalars(select(ImportedFile).where(ImportedFile.status == "imported")).all()
                    ]

            stages["extract"]["status"] = "done"
            stages["extract"]["finished_at"] = now_iso()
            stages["extract"]["summary"] = {"import_ids": extracted_import_ids, "failed": failed_count}
            logs_list.append(f"[{now_iso()}] Stage extract done: {len(extracted_import_ids)} extracted, {failed_count} failed.")
            _save_progress("map")
        else:
            extracted_import_ids = list((stages["extract"].get("summary") or {}).get("import_ids", []))

        # ── STAGE 3: MAP (quarantine unseen/low-confidence layouts without blocking) ──
        approved_import_ids: list[int] = []
        if stages["map"]["status"] != "done":
            stages["map"]["status"] = "running"
            stages["map"]["started_at"] = now_iso()
            _save_progress("map")
            if stage_hook:
                stage_hook("map")

            with session_factory.begin() as s:
                profiles = {
                    p.layout_key: ApprovedProfile(p.layout_key, p.header_row, json.loads(p.mapping_json))
                    for p in s.scalars(select(MappingProfile).where(MappingProfile.approved == 1)).all()
                }
                auto_thresh = processing_cfg.get("auto_accept_threshold")
                tmp_root = data_dir / "tmp"

                for imp_id in extracted_import_ids:
                    imp = s.get(ImportedFile, imp_id)
                    if imp is None or imp.status != "imported" or not Path(imp.path).is_file():
                        continue
                    try:
                        parsed = parse_file(Path(imp.path), tmp_root=tmp_root)
                    except Exception as exc:
                        failed_count += 1
                        file_outcomes.append({"file": imp.display_name, "status": "failed", "reason": str(exc)})
                        continue

                    file_quarantined = False
                    for tbl in parsed.tables:
                        prop = detect_table_mapping(tbl)
                        if not prop.is_kpi_table:
                            continue
                        if prop.layout_key in profiles:
                            continue
                        # Optional auto-accept threshold (off by default)
                        if (
                            auto_thresh is not None
                            and prop.min_confidence >= float(auto_thresh)
                        ):
                            ts = now_iso()
                            s.add(
                                MappingProfile(
                                    layout_key=prop.layout_key,
                                    name=f"Auto-accepted ({imp.display_name})",
                                    header_row=prop.header_row,
                                    headers_json=json.dumps(list(prop.headers)),
                                    mapping_json=json.dumps(dict(prop.mapping)),
                                    confidence_json=json.dumps(dict(prop.confidences)),
                                    approved=1,
                                    created_at=ts,
                                    updated_at=ts,
                                )
                            )
                            profiles[prop.layout_key] = ApprovedProfile(prop.layout_key, prop.header_row, dict(prop.mapping))
                            continue

                        # Quarantine this file — never guess!
                        file_quarantined = True
                        existing_rev = s.scalar(
                            select(MappingReviewRow).where(
                                MappingReviewRow.import_id == imp.id,
                                MappingReviewRow.source_table == tbl.name,
                            )
                        )
                        reason = (
                            f"Unseen layout (confidence {prop.min_confidence:.0%}). Approve once in Data Processing to auto-reprocess."
                        )
                        sample_json = (
                            "[]"
                            if no_retention_mode
                            else json.dumps(tbl.rows[prop.header_row + 1 : prop.header_row + 6])
                        )
                        if existing_rev is None:
                            existing_rev = MappingReviewRow(
                                import_id=imp.id,
                                source_file=imp.display_name,
                                source_table=tbl.name,
                                layout_key=prop.layout_key,
                                header_row=prop.header_row,
                                headers_json=json.dumps(list(prop.headers)),
                                suggested_mapping_json=json.dumps(dict(prop.mapping)),
                                confidence_json=json.dumps(dict(prop.confidences)),
                                sample_rows_json=sample_json,
                                status="pending",
                                reason=reason,
                            )
                            s.add(existing_rev)
                            s.flush()
                        else:
                            existing_rev.status = "pending"
                            existing_rev.reason = reason

                        _record_exception(
                            s, recipe_id=recipe_id, run_id=run_id, kind="unseen_layout", severity="warning",
                            title=f"Layout review needed: {imp.display_name}",
                            reason=reason, action_hint="review_mapping",
                            source_file=imp.display_name, layout_key=prop.layout_key,
                            import_id=imp.id, review_id=existing_rev.id,
                        )
                        push_notification(
                            s, kind="quarantine", severity="warning",
                            title=f"File quarantined: {imp.display_name}",
                            message="New layout detected. Approve the column mapping once to reprocess automatically.",
                            action_route="/processing", recipe_id=recipe_id, run_id=run_id,
                            os_notify=bool(notif_cfg.get("os_notify", True)),
                        )

                    if file_quarantined:
                        quarantined_count += 1
                        file_outcomes.append({"file": imp.display_name, "status": "quarantined", "reason": "Awaiting mapping approval"})
                    else:
                        approved_import_ids.append(imp.id)

            stages["map"]["status"] = "done"
            stages["map"]["finished_at"] = now_iso()
            stages["map"]["summary"] = {"approved_import_ids": approved_import_ids, "quarantined": quarantined_count}
            logs_list.append(f"[{now_iso()}] Stage map done: {len(approved_import_ids)} ready, {quarantined_count} quarantined.")
            _save_progress("validate")
        else:
            approved_import_ids = list((stages["map"].get("summary") or {}).get("approved_import_ids", []))
            quarantined_count = int((stages["map"].get("summary") or {}).get("quarantined", 0))

        # ── STAGE 4 & 5: VALIDATE & COMPUTE ───────────────────────────────────────
        if stages["validate"]["status"] != "done" or stages["compute"]["status"] != "done":
            stages["validate"]["status"] = "running"
            stages["validate"]["started_at"] = now_iso()
            _save_progress("validate")
            if stage_hook:
                stage_hook("validate")

            validation_policy = processing_cfg.get("validation_policy", "continue_flagged")
            with session_factory.begin() as s:
                profiles = {
                    p.layout_key: ApprovedProfile(p.layout_key, p.header_row, json.loads(p.mapping_json))
                    for p in s.scalars(select(MappingProfile).where(MappingProfile.approved == 1)).all()
                }
                formulas = [f for f in ensure_default_formulas(s) if f.enabled]
                # Consolidate all imported files with approved profiles (idempotent rebuild of KPI records)
                all_imports = s.scalars(select(ImportedFile).where(ImportedFile.status == "imported").order_by(ImportedFile.id)).all()
                table_inputs: list[TableInput] = []
                tmp_root = data_dir / "tmp"
                for imp in all_imports:
                    if not Path(imp.path).is_file():
                        continue
                    try:
                        parsed = parse_file(Path(imp.path), tmp_root=tmp_root)
                        for tbl in parsed.tables:
                            prop = detect_table_mapping(tbl)
                            if prop.is_kpi_table and prop.layout_key in profiles:
                                table_inputs.append(TableInput(import_id=imp.id, source_file=imp.display_name, table=tbl))
                    except Exception:
                        continue

                stages["validate"]["status"] = "done"
                stages["validate"]["finished_at"] = now_iso()
                stages["validate"]["summary"] = {"tables_validated": len(table_inputs), "policy": validation_policy}

                stages["compute"]["status"] = "running"
                stages["compute"]["started_at"] = now_iso()
                if stage_hook:
                    stage_hook("compute")

                if table_inputs:
                    pipe_res = run_pipeline(table_inputs, profiles, formulas=formulas)
                    # Check per-recipe validation policy
                    files_with_errors = {i.source_file for i in pipe_res.issues if i.severity == "error"}
                    if validation_policy == "fail_file" and files_with_errors:
                        for fname in sorted(files_with_errors):
                            failed_count += 1
                            file_outcomes.append({"file": fname, "status": "failed", "reason": "Validation errors (policy=fail_file)"})
                            _record_exception(
                                s, recipe_id=recipe_id, run_id=run_id, kind="validation_failed", severity="error",
                                title=f"Validation failed: {fname}", reason="File had validation errors under fail_file policy.",
                                source_file=fname,
                            )

                    s.execute(delete(KpiRecord))
                    s.execute(delete(CleaningLogEntry))
                    s.execute(delete(DataQualityIssueRow))
                    in_memory_rec_rows.clear()
                    in_memory_iss_rows.clear()
                    for idx_rec, rec in enumerate(pipe_res.records, start=1):
                        if validation_policy == "fail_file" and rec.source_file in files_with_errors:
                            continue
                        row_obj = KpiRecord(
                            import_id=rec.import_id, source_file=rec.source_file, source_table=rec.source_table,
                            source_row=rec.source_row, employee_id=rec.employee_id, employee_name=rec.employee_name,
                            canonical_employee_key=rec.canonical_employee_key, department=rec.department,
                            period=rec.period, kpi_name=rec.kpi_name, target=rec.target, actual=rec.actual,
                            unit=rec.unit, status=rec.status, rejection_reason=rec.rejection_reason,
                            kpi_values_json=json.dumps(rec.kpi_values),
                        )
                        if no_retention_mode:
                            row_obj.id = idx_rec
                            in_memory_rec_rows.append(row_obj)
                        else:
                            s.add(row_obj)
                        records_computed += 1
                    if not no_retention_mode:
                        for cl in pipe_res.cleaning_changes:
                            s.add(
                                CleaningLogEntry(
                                    import_id=cl.import_id, source_file=cl.source_file, source_table=cl.source_table,
                                    source_row=cl.source_row, field=cl.field, raw_value=cl.raw_value,
                                    cleaned_value=cl.cleaned_value, rule=cl.rule,
                                )
                            )
                    for idx_iss, iss in enumerate(pipe_res.issues, start=1):
                        iss_obj = DataQualityIssueRow(
                            import_id=iss.import_id, source_file=iss.source_file, source_table=iss.source_table,
                            source_row=iss.source_row, severity=iss.severity, code=iss.code,
                            field=iss.field, raw_value=iss.raw_value, message=iss.message,
                        )
                        if no_retention_mode:
                            iss_obj.id = idx_iss
                            in_memory_iss_rows.append(iss_obj)
                        else:
                            s.add(iss_obj)

                # Record idempotent processed items in automation_run_items (unless file-hash recording is disabled in no-retention mode)
                for item in deduped_paths:
                    if item.get("import_id") in approved_import_ids:
                        processed_count += 1
                        file_outcomes.append({"file": item["display_name"], "status": "processed", "reason": None})
                        if not (no_retention_mode and not record_file_hashes):
                            exists_item = s.scalar(
                                select(AutomationRunItem).where(
                                    AutomationRunItem.recipe_id == recipe_id,
                                    AutomationRunItem.recipe_version == recipe_version,
                                    AutomationRunItem.item_key == item["item_key"],
                                )
                            )
                            if exists_item is None:
                                s.add(
                                    AutomationRunItem(
                                        run_id=run_id, recipe_id=recipe_id, recipe_version=recipe_version,
                                        item_key=item["item_key"], source_kind=item["source_kind"],
                                        source_ref=item["source_ref"], sha256=item.get("sha256"),
                                        import_id=item.get("import_id"), status="processed", created_at=now_iso(),
                                    )
                                )
                            else:
                                exists_item.status = "processed"
                                exists_item.run_id = run_id

            stages["compute"]["status"] = "done"
            stages["compute"]["finished_at"] = now_iso()
            stages["compute"]["summary"] = {"records_computed": records_computed}
            logs_list.append(f"[{now_iso()}] Stages validate+compute done: {records_computed} KPI record(s) computed.")
            _save_progress("report")

        # ── STAGE 6: REPORT ───────────────────────────────────────────────────────
        if stages["report"]["status"] != "done":
            stages["report"]["status"] = "running"
            stages["report"]["started_at"] = now_iso()
            _save_progress("report")
            if stage_hook:
                stage_hook("report")

            from app.core.config import resolve_reports_dir

            formats = [f.lower() for f in (outputs_cfg.get("formats") or ["xlsx", "html"])]
            date_tag = datetime.now(UTC).strftime("%Y-%m-%d")
            folder_sub = str(outputs_cfg.get("folder_pattern") or "{date}").replace("{date}", date_tag).strip("/\\")
            out_dir = resolve_reports_dir(data_dir, app_settings.reports_output_dir) / (folder_sub or date_tag)
            out_dir.mkdir(parents=True, exist_ok=True)

            with session_factory.begin() as s:
                if no_retention_mode:
                    rec_rows = list(in_memory_rec_rows)
                    iss_rows = list(in_memory_iss_rows)
                else:
                    rec_rows = list(s.scalars(select(KpiRecord).order_by(KpiRecord.id)).all())
                    iss_rows = list(s.scalars(select(DataQualityIssueRow).order_by(DataQualityIssueRow.id)).all())
                if rec_rows:
                    tpl_id = outputs_cfg.get("template_id")
                    tpl = s.get(ReportTemplate, tpl_id) if tpl_id else ensure_default_template(s)
                    if tpl is None:
                        tpl = ensure_default_template(s)
                    cfg = ReportConfig(
                        title=tpl.title, branding_text=tpl.branding_text,
                        sheets=tuple(json.loads(tpl.sheets_json)), kpi_filter=tuple(json.loads(tpl.kpi_filter_json)),
                        utf8_bom=bool(tpl.include_bom),
                    )
                    ds = build_report_dataset(record_inputs_from_orm(rec_rows), issue_inputs_from_orm(iss_rows), cfg)
                    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%f")

                    for fmt in formats:
                        if fmt == "xlsx":
                            p = out_dir / f"kpi_report_{stamp}.xlsx"
                            generate_excel_workbook(ds, p, cfg)
                            digest, sz = sha256_file(p), p.stat().st_size
                        elif fmt == "pdf":
                            p = out_dir / f"kpi_summary_{stamp}.pdf"
                            generate_pdf_report(ds, p, cfg)
                            digest, sz = sha256_file(p), p.stat().st_size
                        elif fmt == "csv":
                            p = out_dir / f"kpi_csv_{stamp}"
                            written = generate_csv_bundle(ds, p, cfg)
                            digest = sha256_file(written[0]) if written else ""
                            sz = sum(f.stat().st_size for f in written)
                        elif fmt == "html":
                            p = out_dir / f"kpi_dashboard_{stamp}.html"
                            dash_payload = build_dashboard_data(records_from_orm(rec_rows))
                            generate_standalone_html_dashboard(dash_payload, p, title=tpl.title)
                            digest, sz = sha256_file(p), p.stat().st_size
                        else:
                            continue

                        if no_retention_mode and not record_job_history:
                            outputs_list.append({"format": fmt, "path": str(p), "report_id": None, "size_bytes": sz})
                        else:
                            hist = ReportHistory(
                                template_id=tpl.id, template_name=f"Auto: {recipe_name}",
                                format=fmt, title=tpl.title, output_path=str(p),
                                sha256=digest, size_bytes=sz, record_count=ds.total_records,
                                inputs_json=json.dumps(ds.source_files), created_at=now_iso(),
                            )
                            s.add(hist)
                            s.flush()
                            outputs_list.append({"format": fmt, "path": str(p), "report_id": hist.id, "size_bytes": sz})

            stages["report"]["status"] = "done"
            stages["report"]["finished_at"] = now_iso()
            stages["report"]["summary"] = {"generated": len(outputs_list)}
            logs_list.append(f"[{now_iso()}] Stage report done: {len(outputs_list)} report(s) generated.")
            _save_progress("export")

        # ── STAGE 7: EXPORT (M8A: local executes immediately; cloud queues for approval) ──
        if stages["export"]["status"] != "done":
            stages["export"]["status"] = "running"
            stages["export"]["started_at"] = now_iso()
            _save_progress("export")
            if stage_hook:
                stage_hook("export")

            profile_ids: list[int] = [int(x) for x in (exports_cfg.get("profile_ids") or [])]
            profiles_cfg = exports_cfg.get("profiles") or []
            if dry_run:
                export_results.append({"status": "skipped_dry_run", "note": "Dry run skips all exports."})
            else:
                from app.database.models import ExportProfile
                from app.exporters.google_auth import GoogleExportCredentialStore
                from app.exporters.registry import create_default_registry, queue_or_execute_profile_export

                reg = export_registry or create_default_registry(GoogleExportCredentialStore())
                if profile_ids:
                    with session_factory.begin() as s:
                        for pid in profile_ids:
                            prof = s.get(ExportProfile, pid)
                            if prof is None:
                                continue
                            res_dict = queue_or_execute_profile_export(
                                s, reg, prof, data_dir=data_dir, offline_mode=offline_mode, run_id=run_id
                            )
                            export_results.append(res_dict)
                for prof in profiles_cfg:
                    # Backward-compatible inline profile stubs from M7
                    kind = prof.get("kind", "local")
                    export_results.append(
                        {
                            "profile": prof.get("name", "Export"),
                            "kind": kind,
                            "status": "awaiting_approval" if kind == "cloud" else "pending_m8a_connector",
                        }
                    )

            stages["export"]["status"] = "done"
            stages["export"]["finished_at"] = now_iso()
            stages["export"]["summary"] = {"dry_run": dry_run, "exports": len(export_results)}
            logs_list.append(f"[{now_iso()}] Stage export done (dry_run={dry_run}, {len(export_results)} export(s)).")

        final_status = "completed_with_warnings" if (quarantined_count > 0 or failed_count > 0) else "completed"
        with session_factory.begin() as s:
            if no_retention_mode and not record_file_hashes:
                if extracted_import_ids:
                    s.execute(delete(ImportedFile).where(ImportedFile.id.in_(extracted_import_ids)))
                s.execute(delete(AutomationRunItem).where(AutomationRunItem.run_id == run_id))

            if no_retention_mode and not record_job_history:
                s.execute(delete(AutomationRun).where(AutomationRun.id == run_id))
            else:
                r = s.get(AutomationRun, run_id)
                if r:
                    r.status = final_status
                    r.current_stage = "export"
                    r.stages_json = json.dumps(stages)
                    r.file_outcomes_json = json.dumps(file_outcomes)
                    r.outputs_json = json.dumps(outputs_list)
                    r.export_results_json = json.dumps(export_results)
                    r.logs_json = json.dumps(logs_list[-200:])
                    r.files_seen = len(fetched_paths)
                    r.files_processed = processed_count
                    r.files_quarantined = quarantined_count
                    r.files_failed = failed_count
                    r.records_computed = records_computed
                    r.finished_at = now_iso()
                    r.duration_ms = int((time.perf_counter() - t_start) * 1000)
                log_activity(s, "automation", f"Automation run {final_status} ({records_computed} records, {len(outputs_list)} outputs)")
            rec = s.get(AutomationRecipe, recipe_id)
            if rec:
                rec.last_run_at = now_iso()
                if final_status in ("completed", "completed_with_warnings"):
                    rec.last_success_at = rec.last_run_at
            if notif_cfg.get("digest") and not (no_retention_mode and not record_job_history):
                push_notification(
                    s, kind="run_summary", severity="info",
                    title=f"Automation completed: {recipe_name}",
                    message=f"{processed_count} processed, {quarantined_count} quarantined, {len(outputs_list)} report(s) generated.",
                    action_route="/automation", recipe_id=recipe_id, run_id=run_id,
                    os_notify=bool(notif_cfg.get("os_notify", True)),
                )
        in_memory_rec_rows.clear()
        in_memory_iss_rows.clear()
        return run_id

    except Exception as exc:
        log.exception("Automation run %s failed at stage %s", run_id, stages)
        logs_list.append(f"[{now_iso()}] Failed: {exc}")
        with session_factory.begin() as s:
            r = s.get(AutomationRun, run_id)
            if r:
                r.status = "failed"
                r.error_message = str(exc)
                r.finished_at = now_iso()
                r.stages_json = json.dumps(stages)
                r.logs_json = json.dumps(logs_list[-200:])
                r.duration_ms = int((time.perf_counter() - t_start) * 1000)
            if notif_cfg.get("failure_alerts", True):
                push_notification(
                    s, kind="failure", severity="error",
                    title=f"Automation failed: {recipe_name}",
                    message=str(exc), action_route="/automation",
                    recipe_id=recipe_id, run_id=run_id,
                    os_notify=bool(notif_cfg.get("os_notify", True)),
                )
        return run_id


def resume_interrupted_runs(
    session_factory: sessionmaker,
    data_dir: Path,
    *,
    gmail_service: GmailService | None = None,
) -> list[int]:
    """Find any runs left in 'running' status after a crash and resume them."""
    with session_factory() as s:
        stuck = s.scalars(select(AutomationRun).where(AutomationRun.status == "running").order_by(AutomationRun.id)).all()
    resumed: list[int] = []
    for run in stuck:
        run_recipe(
            session_factory,
            data_dir,
            run.recipe_id,
            trigger_type=run.trigger_type,
            dry_run=bool(run.dry_run),
            resume_run_id=run.id,
            gmail_service=gmail_service,
        )
        resumed.append(run.id)
    return resumed


def reprocess_quarantined_for_layout(
    session_factory: sessionmaker,
    data_dir: Path,
    layout_key: str,
    *,
    gmail_service: GmailService | None = None,
) -> list[int]:
    """Called when a mapping profile is approved: resolves open layout exceptions and reprocesses affected recipes."""
    recipe_ids: set[int] = set()
    with session_factory.begin() as s:
        excs = s.scalars(
            select(AutomationException).where(
                AutomationException.layout_key == layout_key,
                AutomationException.status == "open",
            )
        ).all()
        ts = now_iso()
        for e in excs:
            e.status = "resolved"
            e.resolved_at = ts
            if e.recipe_id is not None:
                recipe_ids.add(e.recipe_id)

    triggered_runs: list[int] = []
    for rid in sorted(recipe_ids):
        run_id = run_recipe(
            session_factory,
            data_dir,
            rid,
            trigger_type="reprocess",
            gmail_service=gmail_service,
        )
        triggered_runs.append(run_id)
    return triggered_runs
