"""Gmail API routes (M6B): BYO OAuth setup, PKCE connect, disconnect/revoke, search, download, history."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.app_settings import load_settings, log_activity, now_iso
from app.core.network import EgressBlocked
from app.database.models import GmailDownload
from app.importers.watcher import ingest
from app.integrations.gmail.credentials import (
    GmailAuthError,
    GmailError,
    revoke_google_token,
    run_oauth_desktop_flow,
)
from app.integrations.gmail.service import (
    AttachmentTarget,
    GmailSearchParams,
)

router = APIRouter()


class ClientConfigRequest(BaseModel):
    client_config_json: str = Field(min_length=2, max_length=32_768)


class GmailStatusOut(BaseModel):
    status: str  # not_configured | connected | needs_reauth
    has_client_config: bool
    client_id_hint: str | None = None
    account_email: str | None = None
    scopes: list[str]
    reauth_reason: str | None = None
    offline_mode: bool


class GmailSearchRequest(BaseModel):
    sender: str | None = None
    subject: str | None = None
    keywords: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    has_attachment: bool = True
    filename: str | None = None
    raw_query: str | None = None
    page_token: str | None = None
    max_results: int = Field(default=20, ge=1, le=100)


class AttachmentInfoOut(BaseModel):
    attachment_id: str
    filename: str
    mime_type: str
    size_bytes: int
    supported: bool


class EmailMessageOut(BaseModel):
    message_id: str
    thread_id: str | None
    sender: str
    subject: str
    received_at: str
    snippet: str
    attachments: list[AttachmentInfoOut]


class GmailSearchOut(BaseModel):
    query: str
    messages: list[EmailMessageOut]
    next_page_token: str | None
    result_size_estimate: int


class AttachmentDownloadItem(BaseModel):
    message_id: str = Field(min_length=1, max_length=200)
    attachment_id: str = Field(min_length=1, max_length=512)
    filename: str = Field(min_length=1, max_length=260)
    mime_type: str | None = None
    size_bytes: int = 0
    thread_id: str | None = None
    sender: str | None = None
    subject: str | None = None
    received_at: str | None = None


class DownloadAttachmentsRequest(BaseModel):
    items: list[AttachmentDownloadItem] = Field(min_length=1, max_length=100)
    auto_ingest: bool = True


class GmailDownloadOut(BaseModel):
    id: int
    message_id: str
    thread_id: str | None
    attachment_id: str
    sender: str | None
    subject: str | None
    received_at: str | None
    filename: str
    mime_type: str | None
    size_bytes: int
    sha256: str | None
    local_path: str | None
    import_id: int | None
    status: str
    error_code: str | None
    error_message: str | None
    created_at: str
    updated_at: str


def _dl_out(r: GmailDownload) -> GmailDownloadOut:
    return GmailDownloadOut(
        id=r.id,
        message_id=r.message_id,
        thread_id=r.thread_id,
        attachment_id=r.attachment_id,
        sender=r.sender,
        subject=r.subject,
        received_at=r.received_at,
        filename=r.filename,
        mime_type=r.mime_type,
        size_bytes=r.size_bytes,
        sha256=r.sha256,
        local_path=r.local_path,
        import_id=r.import_id,
        status=r.status,
        error_code=r.error_code,
        error_message=r.error_message,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


def _offline_flag(request: Request) -> bool:
    with request.app.state.session_factory() as session:
        return load_settings(session).offline_mode


def _handle_gmail_exc(exc: Exception) -> HTTPException:
    if isinstance(exc, EgressBlocked):
        return HTTPException(403, str(exc))
    if isinstance(exc, GmailAuthError):
        return HTTPException(401, exc.message)
    if isinstance(exc, GmailError):
        return HTTPException(400, exc.message)
    return HTTPException(502, "Gmail operation failed.")


@router.get("/gmail/status", response_model=GmailStatusOut)
def gmail_status(request: Request) -> GmailStatusOut:
    st = request.app.state.gmail_store.connection_status()
    return GmailStatusOut(**st, offline_mode=_offline_flag(request))


@router.post("/gmail/client-config", response_model=GmailStatusOut)
def save_gmail_client_config(body: ClientConfigRequest, request: Request) -> GmailStatusOut:
    try:
        parsed = json.loads(body.client_config_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Invalid JSON. Paste the Google Cloud Desktop OAuth client JSON.") from exc
    try:
        request.app.state.gmail_store.save_client_config(parsed)
    except GmailError as exc:
        raise HTTPException(400, exc.message) from exc
    with request.app.state.session_factory.begin() as session:
        log_activity(session, "gmail", "Saved Gmail OAuth client configuration in OS credential manager")
    st = request.app.state.gmail_store.connection_status()
    return GmailStatusOut(**st, offline_mode=_offline_flag(request))


@router.post("/gmail/connect", response_model=GmailStatusOut)
def connect_gmail(request: Request) -> GmailStatusOut:
    offline = _offline_flag(request)
    store = request.app.state.gmail_store
    client_cfg = store.load_client_config()
    if client_cfg is None:
        raise HTTPException(400, "Configure a Google Cloud Desktop OAuth client JSON first.")
    try:
        oauth_runner = getattr(request.app.state, "gmail_oauth_runner", run_oauth_desktop_flow)
        creds = oauth_runner(client_cfg, offline_mode=offline)
        email_addr = request.app.state.gmail_service.get_profile_email(creds, offline_mode=offline)
        store.save_token_bundle(creds, account_email=email_addr, needs_reauth=False)
    except Exception as exc:
        raise _handle_gmail_exc(exc) from exc

    with request.app.state.session_factory.begin() as session:
        # M7: unpause any Gmail recipes paused due to expired auth & resolve open auth exceptions
        from app.database.models import AutomationException, AutomationRecipe

        for rec in session.scalars(
            select(AutomationRecipe).where(AutomationRecipe.paused_reason == "gmail_needs_reauth")
        ).all():
            rec.paused_reason = None
            rec.updated_at = now_iso()
        for exc_row in session.scalars(
            select(AutomationException).where(
                AutomationException.kind == "gmail_auth_expired",
                AutomationException.status == "open",
            )
        ).all():
            exc_row.status = "resolved"
            exc_row.resolved_at = now_iso()
        log_activity(session, "gmail", "Connected Gmail account (read-only)")
    st = store.connection_status()
    return GmailStatusOut(**st, offline_mode=offline)


@router.post("/gmail/disconnect", response_model=GmailStatusOut)
def disconnect_gmail(request: Request, clear_client_config: bool = False) -> GmailStatusOut:
    offline = _offline_flag(request)
    store = request.app.state.gmail_store
    bundle = store.load_token_bundle()
    if bundle:
        tok = bundle.get("refresh_token") or bundle.get("token")
        if tok:
            revoker = getattr(request.app.state, "gmail_token_revoker", revoke_google_token)
            revoker(tok, offline_mode=offline)
    if clear_client_config:
        store.clear_all()
    else:
        store.clear_tokens()

    with request.app.state.session_factory.begin() as session:
        log_activity(session, "gmail", "Disconnected Gmail account and cleared local credentials")
    st = store.connection_status()
    return GmailStatusOut(**st, offline_mode=offline)


@router.post("/gmail/search", response_model=GmailSearchOut)
def search_gmail(body: GmailSearchRequest, request: Request) -> GmailSearchOut:
    offline = _offline_flag(request)
    params = GmailSearchParams(
        sender=body.sender,
        subject=body.subject,
        keywords=body.keywords,
        date_from=body.date_from,
        date_to=body.date_to,
        has_attachment=body.has_attachment,
        filename=body.filename,
        raw_query=body.raw_query,
    )
    try:
        res = request.app.state.gmail_service.search(
            params,
            offline_mode=offline,
            page_token=body.page_token,
            max_results=body.max_results,
        )
    except Exception as exc:
        raise _handle_gmail_exc(exc) from exc

    return GmailSearchOut(
        query=res.query,
        next_page_token=res.next_page_token,
        result_size_estimate=res.result_size_estimate,
        messages=[
            EmailMessageOut(
                message_id=m.message_id,
                thread_id=m.thread_id,
                sender=m.sender,
                subject=m.subject,
                received_at=m.received_at,
                snippet=m.snippet,
                attachments=[
                    AttachmentInfoOut(
                        attachment_id=a.attachment_id,
                        filename=a.filename,
                        mime_type=a.mime_type,
                        size_bytes=a.size_bytes,
                        supported=a.supported,
                    )
                    for a in m.attachments
                ],
            )
            for m in res.messages
        ],
    )


@router.post("/gmail/download", response_model=list[GmailDownloadOut])
def download_gmail_attachments(body: DownloadAttachmentsRequest, request: Request) -> list[GmailDownloadOut]:
    offline = _offline_flag(request)
    data_dir = request.app.state.settings.data_dir
    targets = [
        AttachmentTarget(
            message_id=i.message_id,
            attachment_id=i.attachment_id,
            filename=i.filename,
            mime_type=i.mime_type,
            size_bytes=i.size_bytes,
            thread_id=i.thread_id,
            sender=i.sender,
            subject=i.subject,
            received_at=i.received_at,
        )
        for i in body.items
    ]
    try:
        with request.app.state.session_factory.begin() as session:
            rows = request.app.state.gmail_service.fetch_attachments(
                targets,
                session,
                data_dir,
                offline_mode=offline,
                auto_ingest=body.auto_ingest,
            )
            return [_dl_out(r) for r in rows]
    except Exception as exc:
        raise _handle_gmail_exc(exc) from exc


@router.get("/gmail/history", response_model=list[GmailDownloadOut])
def list_gmail_history(request: Request, limit: int = 200) -> list[GmailDownloadOut]:
    limit = max(1, min(limit, 500))
    with request.app.state.session_factory() as session:
        rows = session.scalars(select(GmailDownload).order_by(GmailDownload.id.desc()).limit(limit)).all()
        return [_dl_out(r) for r in rows]


@router.post("/gmail/history/{download_id}/ingest", response_model=GmailDownloadOut)
def ingest_downloaded_attachment(download_id: int, request: Request) -> GmailDownloadOut:
    data_dir = request.app.state.settings.data_dir
    with request.app.state.session_factory.begin() as session:
        row = session.get(GmailDownload, download_id)
        if row is None:
            raise HTTPException(404, "Gmail download record not found.")
        if not row.local_path or not Path(row.local_path).is_file():
            raise HTTPException(409, "Downloaded attachment file is not present on disk.")
        out = ingest(row.local_path, session, data_dir, copy_to_storage=False)
        row.import_id = out.import_id
        row.status = "imported" if out.status in ("processed", "needs_review") else out.status
        row.error_code = out.error_code
        row.error_message = out.error_message
        row.updated_at = now_iso()
        session.flush()
        return _dl_out(row)
