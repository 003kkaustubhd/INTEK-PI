from __future__ import annotations

import time
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app import __version__
from app.database.engine import database_status

router = APIRouter()


class DatabaseHealth(BaseModel):
    ok: bool
    journal_mode: str
    schema_version: int


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    uptime_seconds: float
    database: DatabaseHealth


@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    try:
        db = DatabaseHealth.model_validate(database_status(request.app.state.engine))
        overall: Literal["ok", "degraded"] = "ok" if db.ok else "degraded"
    except Exception:  # noqa: BLE001 - report degraded, never crash the probe
        db = DatabaseHealth(ok=False, journal_mode="unknown", schema_version=0)
        overall = "degraded"
    return HealthResponse(
        status=overall,
        version=__version__,
        uptime_seconds=round(time.monotonic() - request.app.state.started_at, 1),
        database=db,
    )
