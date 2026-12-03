"""Exports API (M8A): destination registry, separate Google Export OAuth, profiles,
consent preview, per-publish approval queue, unpublish/delete, and audit log.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.app_settings import load_settings, log_activity, now_iso
from app.core.network import EgressBlocked
from app.database.models import ExportApproval, ExportAuditLog, ExportProfile
from app.exporters.base import ALL_EXPORT_TABLES, DEFAULT_CLOUD_TABLES
from app.exporters.google_auth import (
    ExportAuthError,
    revoke_export_token,
    run_google_export_oauth,
)
from app.exporters.registry import (
    expire_stale_approvals,
    load_current_dataset,
    queue_or_execute_profile_export,
    write_audit,
)

router = APIRouter()


class GoogleClientConfigReq(BaseModel):
    client_config_json: str = Field(min_length=2, max_length=32_768)


class ExportProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    destination_id: str = Field(min_length=1, max_length=60)
    config: dict[str, Any] = Field(default_factory=dict)
    tables: list[str] = Field(default_factory=lambda: list(DEFAULT_CLOUD_TABLES))
    excluded_fields: list[str] = Field(default_factory=list)
    anonymize_mode: Literal["none", "pseudonymize", "anonymize"] = "none"
    auto_approve: bool = False  # OFF by default per GEMINI.md
    approval_expiry_hours: int = Field(default=72, ge=1, le=720)


class ExportProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    config: dict[str, Any] | None = None
    tables: list[str] | None = None
    excluded_fields: list[str] | None = None
    anonymize_mode: Literal["none", "pseudonymize", "anonymize"] | None = None
    auto_approve: bool | None = None
    approval_expiry_hours: int | None = Field(default=None, ge=1, le=720)


class PreviewExportRequest(BaseModel):
    destination_id: str
    profile_id: int | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    tables: list[str] | None = None
    excluded_fields: list[str] = Field(default_factory=list)
    anonymize_mode: Literal["none", "pseudonymize", "anonymize"] = "none"


class ExecuteExportRequest(BaseModel):
    destination_id: str
    profile_id: int | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    tables: list[str] | None = None
    excluded_fields: list[str] = Field(default_factory=list)
    anonymize_mode: Literal["none", "pseudonymize", "anonymize"] = "none"
    approved: bool = False
    approved_payload_hash: str | None = None


def _offline_mode(request: Request) -> bool:
    with request.app.state.session_factory() as s:
        return load_settings(s).offline_mode


def _profile_out(p: ExportProfile) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "destination_id": p.destination_id,
        "config": json.loads(p.config_json),
        "tables": json.loads(p.tables_json),
        "excluded_fields": json.loads(p.excluded_fields_json),
        "anonymize_mode": p.anonymize_mode,
        "auto_approve": bool(p.auto_approve),
        "approval_expiry_hours": p.approval_expiry_hours,
        "last_remote_id": p.last_remote_id,
        "last_remote_url": p.last_remote_url,
        "last_exported_at": p.last_exported_at,
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }


def _approval_out(a: ExportApproval) -> dict[str, Any]:
    return {
        "id": a.id,
        "profile_id": a.profile_id,
        "profile_name": a.profile_name,
        "destination_id": a.destination_id,
        "run_id": a.run_id,
        "status": a.status,
        "payload_hash": a.payload_hash,
        "preview": json.loads(a.preview_json),
        "remote_id": a.remote_id,
        "remote_url": a.remote_url,
        "looker_url": a.looker_url,
        "error_message": a.error_message,
        "created_at": a.created_at,
        "expires_at": a.expires_at,
        "decided_at": a.decided_at,
    }


@router.get("/exports/destinations")
def list_destinations(request: Request) -> list[dict[str, Any]]:
    offline = _offline_mode(request)
    reg = request.app.state.export_registry
    out: list[dict[str, Any]] = []
    for dest in reg.list_all():
        st = dest.status(offline_mode=offline)
        out.append(
            {
                **asdict(dest.meta),
                "status": asdict(st),
            }
        )
    return out


# ── Separate Google Export OAuth ──────────────────────────────────────────────
@router.get("/exports/google/status")
def google_export_status(request: Request) -> dict[str, Any]:
    st = request.app.state.export_google_store.status_dict()
    return {**st, "offline_mode": _offline_mode(request)}


@router.post("/exports/google/client-config")
def save_google_export_client_config(body: GoogleClientConfigReq, request: Request) -> dict[str, Any]:
    try:
        parsed = json.loads(body.client_config_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Invalid JSON for Google Cloud Desktop OAuth client.") from exc
    try:
        request.app.state.export_google_store.save_client_config(parsed)
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc
    with request.app.state.session_factory.begin() as s:
        log_activity(s, "export", "Saved Google Export OAuth client in OS credential manager")
    return {**request.app.state.export_google_store.status_dict(), "offline_mode": _offline_mode(request)}


@router.post("/exports/google/connect")
def connect_google_export(request: Request) -> dict[str, Any]:
    offline = _offline_mode(request)
    store = request.app.state.export_google_store
    cfg = store.load_client_config()
    if cfg is None:
        raise HTTPException(400, "Configure a Google Cloud Desktop OAuth client JSON in Integrations first.")
    try:
        runner = getattr(request.app.state, "export_google_oauth_runner", run_google_export_oauth)
        creds = runner(cfg, offline_mode=offline)
        store.save_token_bundle(creds, account_email=getattr(creds, "account", None))
    except EgressBlocked as exc:
        raise HTTPException(403, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc

    with request.app.state.session_factory.begin() as s:
        log_activity(s, "export", "Connected Google Export account (separate from Gmail)")
    return {**store.status_dict(), "offline_mode": offline}


@router.post("/exports/google/disconnect")
def disconnect_google_export(request: Request, clear_client_config: bool = False) -> dict[str, Any]:
    offline = _offline_mode(request)
    store = request.app.state.export_google_store
    bundle = store.load_token_bundle()
    if bundle:
        tok = bundle.get("refresh_token") or bundle.get("token")
        if tok:
            revoker = getattr(request.app.state, "export_google_token_revoker", revoke_export_token)
            revoker(tok, offline_mode=offline)
    if clear_client_config:
        store.clear_all()
    else:
        store.clear_tokens()

    with request.app.state.session_factory.begin() as s:
        write_audit(
            s, action="disconnect", destination_id="google_oauth", profile_id=None,
            profile_name="Google Exports", fields=[], row_count=0, payload_hash=None, status="disconnected",
        )
        log_activity(s, "export", "Disconnected Google Export account and deleted local tokens")
    return {**store.status_dict(), "offline_mode": offline}


# ── Export Profiles ───────────────────────────────────────────────────────────
@router.get("/exports/profiles")
def list_export_profiles(request: Request) -> list[dict[str, Any]]:
    with request.app.state.session_factory() as s:
        rows = s.scalars(select(ExportProfile).order_by(ExportProfile.id)).all()
        return [_profile_out(p) for p in rows]


@router.post("/exports/profiles")
def create_export_profile(body: ExportProfileCreate, request: Request) -> dict[str, Any]:
    dest = request.app.state.export_registry.get(body.destination_id)
    if dest is None:
        raise HTTPException(404, f"Unknown destination '{body.destination_id}'.")
    errs = dest.validate_config(body.config)
    if errs:
        raise HTTPException(400, "; ".join(errs))

    tables = [t for t in body.tables if t in ALL_EXPORT_TABLES] or list(DEFAULT_CLOUD_TABLES)
    ts = now_iso()
    with request.app.state.session_factory.begin() as s:
        existing = s.scalar(select(ExportProfile).where(ExportProfile.name == body.name.strip()))
        if existing is not None:
            raise HTTPException(409, "An export profile with this name already exists.")
        row = ExportProfile(
            name=body.name.strip(),
            destination_id=body.destination_id,
            config_json=json.dumps(body.config),
            tables_json=json.dumps(tables),
            excluded_fields_json=json.dumps(body.excluded_fields),
            anonymize_mode=body.anonymize_mode,
            auto_approve=1 if body.auto_approve else 0,
            approval_expiry_hours=body.approval_expiry_hours,
            created_at=ts,
            updated_at=ts,
        )
        s.add(row)
        s.flush()
        log_activity(s, "export", f"Created export profile '{row.name}' ({row.destination_id})")
        return _profile_out(row)


@router.patch("/exports/profiles/{profile_id}")
def update_export_profile(profile_id: int, body: ExportProfileUpdate, request: Request) -> dict[str, Any]:
    with request.app.state.session_factory.begin() as s:
        row = s.get(ExportProfile, profile_id)
        if row is None:
            raise HTTPException(404, "Export profile not found.")
        dest = request.app.state.export_registry.get(row.destination_id)
        if body.config is not None:
            if dest is not None:
                errs = dest.validate_config(body.config)
                if errs:
                    raise HTTPException(400, "; ".join(errs))
            row.config_json = json.dumps(body.config)
        if body.name is not None:
            row.name = body.name.strip()
        if body.tables is not None:
            row.tables_json = json.dumps([t for t in body.tables if t in ALL_EXPORT_TABLES])
        if body.excluded_fields is not None:
            row.excluded_fields_json = json.dumps(body.excluded_fields)
        if body.anonymize_mode is not None:
            row.anonymize_mode = body.anonymize_mode
        if body.auto_approve is not None:
            row.auto_approve = 1 if body.auto_approve else 0
        if body.approval_expiry_hours is not None:
            row.approval_expiry_hours = body.approval_expiry_hours
        row.updated_at = now_iso()
        return _profile_out(row)


@router.delete("/exports/profiles/{profile_id}", status_code=204)
def delete_export_profile(profile_id: int, request: Request) -> None:
    with request.app.state.session_factory.begin() as s:
        row = s.get(ExportProfile, profile_id)
        if row is None:
            raise HTTPException(404, "Export profile not found.")
        s.delete(row)
        log_activity(s, "export", "Deleted an export profile")


@router.post("/exports/profiles/{profile_id}/unpublish")
def unpublish_profile_remote(profile_id: int, request: Request) -> dict[str, Any]:
    offline = _offline_mode(request)
    with request.app.state.session_factory.begin() as s:
        row = s.get(ExportProfile, profile_id)
        if row is None:
            raise HTTPException(404, "Export profile not found.")
        if not row.last_remote_id:
            raise HTTPException(409, "This profile has no published remote resource to unpublish.")
        dest = request.app.state.export_registry.get(row.destination_id)
        if dest is None or not dest.meta.supports_delete:
            raise HTTPException(400, "This destination does not support remote deletion.")
        try:
            ok, msg = dest.delete_remote(row.last_remote_id, json.loads(row.config_json), offline_mode=offline)
        except EgressBlocked as exc:
            raise HTTPException(403, str(exc)) from exc
        if not ok:
            raise HTTPException(400, msg)
        old_id = row.last_remote_id
        row.last_remote_id = None
        row.last_remote_url = None
        write_audit(
            s, action="unpublish", destination_id=row.destination_id, profile_id=row.id,
            profile_name=row.name, fields=[], row_count=0, payload_hash=None,
            status="unpublished", remote_id=old_id,
        )
        return {"unpublished": True, "message": msg}


# ── Preview, Execute & Approval Queue ─────────────────────────────────────────
@router.post("/exports/preview")
def preview_export(body: PreviewExportRequest, request: Request) -> dict[str, Any]:
    dest = request.app.state.export_registry.get(body.destination_id)
    if dest is None:
        raise HTTPException(404, f"Unknown destination '{body.destination_id}'.")

    with request.app.state.session_factory() as s:
        ds = load_current_dataset(s)
        if ds is None:
            raise HTTPException(409, "No processed KPI data exists yet. Run Data Processing first.")
        cfg = dict(body.config)
        tables = body.tables
        excluded = body.excluded_fields
        anon = body.anonymize_mode
        if body.profile_id is not None:
            prof = s.get(ExportProfile, body.profile_id)
            if prof is not None:
                cfg = json.loads(prof.config_json)
                tables = tables or json.loads(prof.tables_json)
                excluded = excluded or json.loads(prof.excluded_fields_json)
                anon = body.anonymize_mode or prof.anonymize_mode

    prev = dest.preview(ds, cfg, table_names=tables, excluded_fields=excluded, anonymize_mode=anon)
    return asdict(prev)


@router.post("/exports/execute")
def execute_export(body: ExecuteExportRequest, request: Request) -> dict[str, Any]:
    offline = _offline_mode(request)
    dest = request.app.state.export_registry.get(body.destination_id)
    if dest is None:
        raise HTTPException(404, f"Unknown destination '{body.destination_id}'.")
    if dest.meta.requires_internet and offline:
        raise HTTPException(403, "Offline mode is ON: cloud exports are blocked.")

    data_dir = request.app.state.settings.data_dir
    with request.app.state.session_factory.begin() as s:
        ds = load_current_dataset(s)
        if ds is None:
            raise HTTPException(409, "No processed KPI data exists yet. Run Data Processing first.")

        prof = s.get(ExportProfile, body.profile_id) if body.profile_id is not None else None
        cfg = json.loads(prof.config_json) if prof else dict(body.config)
        if dest.meta.id == "looker_studio" and not cfg.get("template_report_id"):
            tpl_id = load_settings(s).looker_template_id.strip()
            if tpl_id:
                cfg["template_report_id"] = tpl_id
        tables = body.tables or (json.loads(prof.tables_json) if prof else None)
        excluded = body.excluded_fields or (json.loads(prof.excluded_fields_json) if prof else [])
        anon = body.anonymize_mode or (prof.anonymize_mode if prof else "none")
        profile_name = prof.name if prof else dest.meta.name

        prev = dest.preview(ds, cfg, table_names=tables, excluded_fields=excluded, anonymize_mode=anon)

        # Cloud destinations strictly require explicit approval matching the preview payload hash!
        if dest.meta.requires_approval:
            if not body.approved:
                raise HTTPException(400, "Cloud exports require explicit approval after viewing the preview.")
            if body.approved_payload_hash and body.approved_payload_hash != prev.payload_hash:
                raise HTTPException(409, "Data changed since the preview was generated. Refresh the preview and approve again.")

        try:
            res = dest.export(
                ds, cfg, data_dir=data_dir, offline_mode=offline,
                table_names=tables, excluded_fields=excluded, anonymize_mode=anon,
                existing_remote_id=prof.last_remote_id if prof else None,
            )
        except EgressBlocked as exc:
            raise HTTPException(403, str(exc)) from exc
        except ExportAuthError as exc:
            raise HTTPException(401, exc.message) from exc

        if prof is not None and res.status in ("published", "exported"):
            prof.last_remote_id = res.remote_id or prof.last_remote_id
            prof.last_remote_url = res.remote_url or prof.last_remote_url
            prof.last_exported_at = now_iso()

        write_audit(
            s, action="export", destination_id=dest.meta.id, profile_id=prof.id if prof else None,
            profile_name=profile_name, fields=prev.fields_included, row_count=res.row_count,
            payload_hash=res.payload_hash, status=res.status, remote_id=res.remote_id,
            remote_url=res.remote_url, error_message=res.error_message,
        )
        log_activity(s, "export", f"Exported to {dest.meta.name} ({res.row_count} rows)")
        return asdict(res)


@router.get("/exports/approvals")
def list_export_approvals(request: Request, status: str = "awaiting_approval") -> list[dict[str, Any]]:
    with request.app.state.session_factory.begin() as s:
        expire_stale_approvals(s)
        stmt = select(ExportApproval).order_by(ExportApproval.id.desc())
        if status and status != "all":
            stmt = stmt.where(ExportApproval.status == status)
        rows = s.scalars(stmt.limit(100)).all()
        return [_approval_out(a) for a in rows]


@router.post("/exports/approvals/{approval_id}/approve")
def approve_and_publish(approval_id: int, request: Request) -> dict[str, Any]:
    offline = _offline_mode(request)
    data_dir = request.app.state.settings.data_dir

    with request.app.state.session_factory.begin() as s:
        expire_stale_approvals(s)
        req = s.get(ExportApproval, approval_id)
        if req is None:
            raise HTTPException(404, "Approval request not found.")
        if req.status != "awaiting_approval":
            raise HTTPException(409, f"Approval request is no longer pending (status={req.status}).")
        if offline:
            raise HTTPException(403, "Offline mode is ON: cloud publish is blocked.")

        dest = request.app.state.export_registry.get(req.destination_id)
        if dest is None:
            raise HTTPException(404, f"Unknown destination '{req.destination_id}'.")

        ds = load_current_dataset(s)
        if ds is None:
            raise HTTPException(409, "No processed KPI data exists.")

        prof = s.get(ExportProfile, req.profile_id) if req.profile_id is not None else None
        cfg = json.loads(req.config_json)
        tables = json.loads(req.tables_json)
        excluded = json.loads(req.excluded_fields_json)
        prev_dict = json.loads(req.preview_json)

        try:
            res = dest.export(
                ds, cfg, data_dir=data_dir, offline_mode=offline,
                table_names=tables, excluded_fields=excluded, anonymize_mode=req.anonymize_mode,
                existing_remote_id=prof.last_remote_id if prof else None,
            )
        except EgressBlocked as exc:
            raise HTTPException(403, str(exc)) from exc
        except ExportAuthError as exc:
            raise HTTPException(401, exc.message) from exc

        req.status = "published" if res.status == "published" else "failed"
        req.remote_id = res.remote_id
        req.remote_url = res.remote_url
        req.looker_url = res.looker_url
        req.error_message = res.error_message
        req.decided_at = now_iso()

        if prof is not None and res.status == "published":
            prof.last_remote_id = res.remote_id or prof.last_remote_id
            prof.last_remote_url = res.remote_url or prof.last_remote_url
            prof.last_exported_at = req.decided_at

        write_audit(
            s, action="approve", destination_id=req.destination_id, profile_id=req.profile_id,
            profile_name=req.profile_name, fields=prev_dict.get("fields_included", []),
            row_count=res.row_count, payload_hash=res.payload_hash, status=req.status,
            remote_id=res.remote_id, remote_url=res.remote_url, error_message=res.error_message,
        )
        log_activity(s, "export", f"Approved and published '{req.profile_name}' ({res.row_count} rows)")
        return _approval_out(req)


@router.post("/exports/approvals/{approval_id}/reject")
def reject_approval(approval_id: int, request: Request) -> dict[str, Any]:
    with request.app.state.session_factory.begin() as s:
        req = s.get(ExportApproval, approval_id)
        if req is None:
            raise HTTPException(404, "Approval request not found.")
        req.status = "rejected"
        req.decided_at = now_iso()
        write_audit(
            s, action="reject", destination_id=req.destination_id, profile_id=req.profile_id,
            profile_name=req.profile_name, fields=[], row_count=0, payload_hash=req.payload_hash, status="rejected",
        )
        return _approval_out(req)


@router.get("/exports/audit")
def list_export_audit(request: Request, limit: int = 200) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 500))
    with request.app.state.session_factory() as s:
        rows = s.scalars(select(ExportAuditLog).order_by(ExportAuditLog.id.desc()).limit(limit)).all()
        return [
            {
                "id": r.id,
                "ts": r.ts,
                "action": r.action,
                "destination_id": r.destination_id,
                "profile_id": r.profile_id,
                "profile_name": r.profile_name,
                "fields": json.loads(r.fields_json),
                "row_count": r.row_count,
                "payload_hash": r.payload_hash,
                "status": r.status,
                "remote_id": r.remote_id,
                "remote_url": r.remote_url,
                "error_message": r.error_message,
            }
            for r in rows
        ]
