"""Data for the Overview page. Counters are real values from the database: until the import
and processing milestones exist they are genuinely zero, so nothing here is invented."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from app.api.automation import count_enabled_recipes
from app.api.imports import count_imported
from app.api.processing import count_processed_documents
from app.api.reports import count_reports_generated
from app.core.app_settings import load_settings
from app.database.models import ActivityLog
from app.integrations.gmail.service import count_gmail_imported

router = APIRouter()


class Counters(BaseModel):
    emails_imported: int = 0  # M6B
    files_imported: int = 0  # M2
    documents_processed: int = 0  # M2/M3
    reports_generated: int = 0  # M4
    scheduled_jobs: int = 0  # M7


class ActivityItem(BaseModel):
    ts: str
    kind: str
    message: str


class GmailStatus(BaseModel):
    status: Literal["not_configured", "connected", "needs_reauth"] = "not_configured"


class OverviewResponse(BaseModel):
    counters: Counters
    gmail: GmailStatus
    offline_mode: bool
    recent_activity: list[ActivityItem]


@router.get("/overview", response_model=OverviewResponse)
def overview(request: Request) -> OverviewResponse:
    gmail_st = "not_configured"
    if hasattr(request.app.state, "gmail_store"):
        raw_st = request.app.state.gmail_store.connection_status().get("status")
        if raw_st in ("not_configured", "connected", "needs_reauth"):
            gmail_st = raw_st
    with request.app.state.session_factory() as session:
        rows = session.scalars(select(ActivityLog).order_by(ActivityLog.id.desc()).limit(10)).all()
        return OverviewResponse(
            counters=Counters(
                emails_imported=count_gmail_imported(session),
                files_imported=count_imported(session),
                documents_processed=count_processed_documents(session),
                reports_generated=count_reports_generated(session),
                scheduled_jobs=count_enabled_recipes(session),
            ),
            gmail=GmailStatus(status=gmail_st),
            offline_mode=load_settings(session).offline_mode,
            recent_activity=[ActivityItem(ts=r.ts, kind=r.kind, message=r.message) for r in rows],
        )
