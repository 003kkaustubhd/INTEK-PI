from __future__ import annotations

from fastapi import APIRouter, Request

from app.core.app_settings import AppSettings, AppSettingsUpdate, load_settings, save_settings

router = APIRouter()


@router.get("/settings", response_model=AppSettings)
def get_settings(request: Request) -> AppSettings:
    with request.app.state.session_factory() as session:
        return load_settings(session)


@router.put("/settings", response_model=AppSettings)
def put_settings(update: AppSettingsUpdate, request: Request) -> AppSettings:
    with request.app.state.session_factory.begin() as session:
        return save_settings(session, update)
