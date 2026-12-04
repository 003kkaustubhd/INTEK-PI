"""FastAPI application factory."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy.orm import sessionmaker

from app import __version__
from app.api import (
    analytics,
    automation,
    dashboards,
    email_sources,
    exports,
    gmail,
    health,
    imports,
    overview,
    privacy,
    processing,
    reports,
    settings as settings_api,
    updates,
    watched_folders,
)
from app.core.app_settings import log_activity
from app.core.config import Settings
from app.database.engine import create_db_engine, init_database
from app.exporters.google_auth import GoogleExportCredentialStore
from app.exporters.registry import create_default_registry
from app.importers.watcher import FolderWatcherManager
from app.integrations.email_sources.imap_source import ImapEmailSource
from app.integrations.email_sources.microsoft_source import Microsoft365EmailSource
from app.integrations.gmail.credentials import KeyringCredentialStore
from app.integrations.gmail.service import GmailService
from app.security.auth import require_token
from app.security.permissions import restrict_directory_to_current_user

log = logging.getLogger("kpi.api")


def create_app(settings: Settings) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ok_perm, _ = restrict_directory_to_current_user(settings.data_dir)
        app.state.permissions_hardened = ok_perm
        engine = create_db_engine(settings.db_path)
        version = init_database(engine)
        app.state.engine = engine
        app.state.session_factory = sessionmaker(engine, expire_on_commit=False)
        app.state.gmail_store = KeyringCredentialStore()
        app.state.gmail_service = GmailService(app.state.gmail_store)
        app.state.ms365_source = Microsoft365EmailSource()
        app.state.imap_source = ImapEmailSource()
        app.state.export_google_store = GoogleExportCredentialStore()
        app.state.export_registry = create_default_registry(app.state.export_google_store)
        watcher = FolderWatcherManager(app.state.session_factory, settings.data_dir)
        app.state.watcher = watcher
        watcher.start()
        with app.state.session_factory.begin() as session:
            log_activity(session, "system", f"Backend started (schema v{version})")
        log.info("Backend %s started; schema v%s", __version__, version)
        yield
        watcher.stop()
        engine.dispose()
        log.info("Backend stopped")

    # No /docs or /openapi.json: they would be unauthenticated endpoints.
    app = FastAPI(
        title="INTEK-PI",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.started_at = time.monotonic()

    @app.middleware("http")
    async def request_log(request: Request, call_next):  # noqa: ANN001, ANN202
        start = time.perf_counter()
        response = await call_next(request)
        # Method, path and status only: no query string, headers or body.
        log.info(
            "%s %s -> %s (%.0f ms)",
            request.method,
            request.url.path,
            response.status_code,
            (time.perf_counter() - start) * 1000,
        )
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    # Defends against DNS-rebinding: only loopback host names are accepted.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    # Every router is protected at include time, so a new route cannot forget auth.
    protected = [Depends(require_token)]
    app.include_router(health.router, prefix="/api/v1", dependencies=protected)
    app.include_router(settings_api.router, prefix="/api/v1", dependencies=protected)
    app.include_router(overview.router, prefix="/api/v1", dependencies=protected)
    app.include_router(imports.router, prefix="/api/v1", dependencies=protected)
    app.include_router(processing.router, prefix="/api/v1", dependencies=protected)
    app.include_router(analytics.router, prefix="/api/v1", dependencies=protected)
    app.include_router(reports.router, prefix="/api/v1", dependencies=protected)
    app.include_router(dashboards.router, prefix="/api/v1", dependencies=protected)
    app.include_router(watched_folders.router, prefix="/api/v1", dependencies=protected)
    app.include_router(gmail.router, prefix="/api/v1", dependencies=protected)
    app.include_router(email_sources.router, prefix="/api/v1", dependencies=protected)
    app.include_router(automation.router, prefix="/api/v1", dependencies=protected)
    app.include_router(exports.router, prefix="/api/v1", dependencies=protected)
    app.include_router(privacy.router, prefix="/api/v1", dependencies=protected)
    app.include_router(updates.router, prefix="/api/v1", dependencies=protected)
    return app
