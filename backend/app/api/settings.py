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
        saved = save_settings(session, update)
    if update.reports_output_dir is not None:
        marker = request.app.state.settings.data_dir / "reports_dir.txt"
        custom = saved.reports_output_dir.strip()
        if custom:
            marker.write_text(custom, encoding="utf-8")
        else:
            marker.unlink(missing_ok=True)
    return saved
