"""App settings: validated, persisted in SQLite, with safe defaults."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import ActivityLog, Setting


class AppSettings(BaseModel):
    """All user-editable settings. Add new fields with a safe default."""

    model_config = ConfigDict(extra="forbid")

    # Master switch: when true, no internet traffic may leave the backend.
    # Defaults to false; Gmail and publishing stay inactive until an account is connected.
    offline_mode: bool = False
    # Optional auto-accept for new file layouts above confidence threshold (OFF by default).
    auto_accept_mappings: bool = False
    mapping_confidence_threshold: float = Field(default=0.80, ge=0.5, le=1.0)
    # M8B No-retention mode: process in memory and write only generated reports.
    no_retention_mode: bool = False
    record_file_hashes: bool = True
    record_job_history: bool = True
    # Custom folder path for generated reports (empty = default Desktop/INTEK-PI Reports).
    reports_output_dir: str = ""
    # First-run welcome setup completion flag.
    onboarding_completed: bool = False
    # Optional Master Looker Studio template report ID (c.reportId for 1-click styled reports).
    looker_template_id: str = ""
    # In-app update check on launch (always blocked when offline_mode is ON).
    check_updates_on_launch: bool = True


class AppSettingsUpdate(BaseModel):
    """Partial update; unknown keys are rejected so typos are not silently stored."""

    model_config = ConfigDict(extra="forbid")

    offline_mode: bool | None = None
    auto_accept_mappings: bool | None = None
    mapping_confidence_threshold: float | None = Field(default=None, ge=0.5, le=1.0)
    no_retention_mode: bool | None = None
    record_file_hashes: bool | None = None
    record_job_history: bool | None = None
    reports_output_dir: str | None = None
    onboarding_completed: bool | None = None
    looker_template_id: str | None = None
    check_updates_on_launch: bool | None = None


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def load_settings(session: Session) -> AppSettings:
    stored = {row.key: json.loads(row.value) for row in session.scalars(select(Setting))}
    known = {k: v for k, v in stored.items() if k in AppSettings.model_fields}
    return AppSettings(**known)


def save_settings(session: Session, update: AppSettingsUpdate) -> AppSettings:
    changes = update.model_dump(exclude_none=True)
    for key, value in changes.items():
        row = session.get(Setting, key)
        if row is None:
            session.add(Setting(key=key, value=json.dumps(value), updated_at=now_iso()))
        else:
            row.value = json.dumps(value)
            row.updated_at = now_iso()
    if changes:
        # Setting names and booleans only; never free text or personal data.
        log_activity(session, "settings", "Settings changed: " + ", ".join(sorted(changes)))
    session.flush()
    return load_settings(session)


def log_activity(session: Session, kind: str, message: str) -> None:
    session.add(ActivityLog(ts=now_iso(), kind=kind, message=message))
