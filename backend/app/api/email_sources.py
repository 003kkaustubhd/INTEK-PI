"""Pluggable Email Sources API (v1.1): Microsoft 365 (Graph Mail.Read) and Generic Read-Only IMAP."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.app_settings import load_settings, log_activity
from app.core.network import EgressBlocked
from app.integrations.email_sources.base import EmailSourceError

router = APIRouter()


class ImapConnectRequest(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=993, ge=1, le=65535)
    email: str = Field(min_length=3, max_length=255)
    app_password: str = Field(min_length=1, max_length=512)
    mailbox: str = Field(default="INBOX", max_length=120)


class MicrosoftConfigRequest(BaseModel):
    client_id: str = Field(min_length=1, max_length=255)
    tenant_id: str = Field(default="common", max_length=128)


class EmailSearchRequest(BaseModel):
    sender: str | None = None
    subject: str | None = None
    max_results: int = Field(default=20, ge=1, le=50)


class EmailDownloadRequest(BaseModel):
    targets: list[dict[str, str]]
    auto_ingest: bool = True


def _offline(request: Request) -> bool:
    with request.app.state.session_factory() as s:
        return load_settings(s).offline_mode


@router.get("/email-sources/status")
def get_email_sources_status(request: Request) -> dict[str, Any]:
    off = _offline(request)
    return {
        "offline_mode": off,
        "microsoft365": request.app.state.ms365_source.status(offline_mode=off),
        "imap": request.app.state.imap_source.status(offline_mode=off),
    }


@router.post("/email-sources/imap/connect")
def connect_imap(body: ImapConnectRequest, request: Request) -> dict[str, Any]:
    off = _offline(request)
    try:
        st = request.app.state.imap_source.connect(
            host=body.host,
            port=body.port,
            email_address=body.email,
            app_password=body.app_password,
            mailbox=body.mailbox,
            offline_mode=off,
        )
    except EgressBlocked as exc:
        raise HTTPException(403, str(exc)) from exc
    except EmailSourceError as exc:
        raise HTTPException(400, exc.message) from exc
    with request.app.state.session_factory.begin() as s:
        log_activity(s, "email", "Connected read-only IMAP email source")
    return st


@router.post("/email-sources/imap/search")
def search_imap(body: EmailSearchRequest, request: Request) -> dict[str, Any]:
    off = _offline(request)
    try:
        res = request.app.state.imap_source.search(
            sender=body.sender,
            subject=body.subject,
            max_results=body.max_results,
            offline_mode=off,
        )
        return asdict(res)
    except EgressBlocked as exc:
        raise HTTPException(403, str(exc)) from exc
    except EmailSourceError as exc:
        raise HTTPException(400, exc.message) from exc


@router.post("/email-sources/imap/download")
def download_imap(body: EmailDownloadRequest, request: Request) -> list[dict[str, Any]]:
    off = _offline(request)
    try:
        with request.app.state.session_factory.begin() as s:
            return request.app.state.imap_source.download_attachments(
                targets=body.targets,
                session=s,
                data_dir=request.app.state.settings.data_dir,
                offline_mode=off,
                auto_ingest=body.auto_ingest,
            )
    except EgressBlocked as exc:
        raise HTTPException(403, str(exc)) from exc
    except EmailSourceError as exc:
        raise HTTPException(400, exc.message) from exc


@router.post("/email-sources/imap/disconnect")
def disconnect_imap(request: Request) -> dict[str, Any]:
    st = request.app.state.imap_source.disconnect()
    with request.app.state.session_factory.begin() as s:
        log_activity(s, "email", "Disconnected read-only IMAP email source")
    return st


@router.post("/email-sources/microsoft/config")
def save_microsoft_config(body: MicrosoftConfigRequest, request: Request) -> dict[str, Any]:
    try:
        return request.app.state.ms365_source.save_client_config(
            client_id=body.client_id,
            tenant_id=body.tenant_id,
        )
    except EmailSourceError as exc:
        raise HTTPException(400, exc.message) from exc


@router.post("/email-sources/microsoft/connect")
def connect_microsoft(request: Request) -> dict[str, Any]:
    off = _offline(request)
    try:
        st = request.app.state.ms365_source.connect(offline_mode=off)
    except EgressBlocked as exc:
        raise HTTPException(403, str(exc)) from exc
    except EmailSourceError as exc:
        raise HTTPException(400, exc.message) from exc
    with request.app.state.session_factory.begin() as s:
        log_activity(s, "email", "Connected Microsoft 365 read-only email source")
    return st


@router.post("/email-sources/microsoft/search")
def search_microsoft(body: EmailSearchRequest, request: Request) -> dict[str, Any]:
    off = _offline(request)
    try:
        res = request.app.state.ms365_source.search(
            sender=body.sender,
            subject=body.subject,
            max_results=body.max_results,
            offline_mode=off,
        )
        return asdict(res)
    except EgressBlocked as exc:
        raise HTTPException(403, str(exc)) from exc
    except EmailSourceError as exc:
        raise HTTPException(400, exc.message) from exc


@router.post("/email-sources/microsoft/download")
def download_microsoft(body: EmailDownloadRequest, request: Request) -> list[dict[str, Any]]:
    off = _offline(request)
    try:
        with request.app.state.session_factory.begin() as s:
            return request.app.state.ms365_source.download_attachments(
                targets=body.targets,
                session=s,
                data_dir=request.app.state.settings.data_dir,
                offline_mode=off,
                auto_ingest=body.auto_ingest,
            )
    except EgressBlocked as exc:
        raise HTTPException(403, str(exc)) from exc
    except EmailSourceError as exc:
        raise HTTPException(400, exc.message) from exc


@router.post("/email-sources/microsoft/disconnect")
def disconnect_microsoft(request: Request) -> dict[str, Any]:
    st = request.app.state.ms365_source.disconnect()
    with request.app.state.session_factory.begin() as s:
        log_activity(s, "email", "Disconnected Microsoft 365 email source")
    return st
