"""Dashboards API: pre-aggregated chart data, employee drill-down, CSV export, and standalone offline HTML export."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.analytics.dashboard import (
    DashboardFilters,
    build_dashboard_data,
    build_employee_drilldown,
    dashboard_to_csv_bytes,
    records_from_orm,
)
from app.api.reports import ReportHistoryOut, _hist_out
from app.core.app_settings import log_activity, now_iso
from app.database.models import KpiRecord, ReportHistory
from app.importers.service import sha256_file
from app.reporting.html_dashboard import generate_standalone_html_dashboard

router = APIRouter()


class HtmlExportRequest(BaseModel):
    period: str | None = None
    department: str | None = None
    employee: str | None = None
    kpi_name: str | None = None
    title: str = Field(default="INTEK-PI — Interactive Dashboard", min_length=1, max_length=160)
    theme: Literal["light", "dark"] = "light"


@router.get("/dashboards/overview")
def get_dashboard_overview(
    request: Request,
    period: str | None = None,
    department: str | None = None,
    employee: str | None = None,
    kpi_name: str | None = None,
) -> dict[str, Any]:
    with request.app.state.session_factory() as session:
        rows = session.scalars(select(KpiRecord).order_by(KpiRecord.id)).all()
    recs = records_from_orm(rows)
    flt = DashboardFilters(
        period=period or None,
        department=department or None,
        employee=employee or None,
        kpi_name=kpi_name or None,
    )
    return build_dashboard_data(recs, flt)


@router.get("/dashboards/employee/{employee_key:path}")
def get_employee_drilldown(
    employee_key: str,
    request: Request,
    period: str | None = None,
    department: str | None = None,
    kpi_name: str | None = None,
) -> dict[str, Any]:
    with request.app.state.session_factory() as session:
        rows = session.scalars(select(KpiRecord).order_by(KpiRecord.id)).all()
    recs = records_from_orm(rows)
    flt = DashboardFilters(
        period=period or None,
        department=department or None,
        kpi_name=kpi_name or None,
    )
    data = build_employee_drilldown(recs, employee_key, flt)
    if data is None:
        raise HTTPException(404, "No records found for this employee under the active filters.")
    return data


@router.get("/dashboards/export-csv")
def export_dashboard_csv(
    request: Request,
    period: str | None = None,
    department: str | None = None,
    employee: str | None = None,
    kpi_name: str | None = None,
    utf8_bom: bool = True,
) -> Response:
    with request.app.state.session_factory() as session:
        rows = session.scalars(select(KpiRecord).order_by(KpiRecord.id)).all()
    if not rows:
        raise HTTPException(409, "No processed KPI records exist yet.")
    payload = build_dashboard_data(
        records_from_orm(rows),
        DashboardFilters(
            period=period or None,
            department=department or None,
            employee=employee or None,
            kpi_name=kpi_name or None,
        ),
    )
    csv_bytes = dashboard_to_csv_bytes(payload, utf8_bom=utf8_bom)
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="kpi_dashboard_summary.csv"'},
    )


@router.post("/dashboards/export-html", response_model=ReportHistoryOut)
def export_dashboard_html(body: HtmlExportRequest, request: Request) -> ReportHistoryOut:
    from app.core.app_settings import load_settings
    from app.core.config import resolve_reports_dir

    with request.app.state.session_factory.begin() as session:
        app_cfg = load_settings(session)
        reports_dir = resolve_reports_dir(request.app.state.settings.data_dir, app_cfg.reports_output_dir)
        reports_dir.mkdir(parents=True, exist_ok=True)
        rows = session.scalars(select(KpiRecord).order_by(KpiRecord.id)).all()
        if not rows:
            raise HTTPException(409, "No processed KPI records exist yet. Run Data Processing first.")
        recs = records_from_orm(rows)
        flt = DashboardFilters(
            period=body.period or None,
            department=body.department or None,
            employee=body.employee or None,
            kpi_name=body.kpi_name or None,
        )
        payload = build_dashboard_data(recs, flt)
        source_files = sorted({r.source_file for r in recs})

        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%f")
        out_path = reports_dir / f"kpi_dashboard_{stamp}.html"
        generate_standalone_html_dashboard(
            payload,
            out_path,
            title=body.title,
            initial_theme=body.theme,
        )

        hist = ReportHistory(
            template_id=None,
            template_name="Interactive HTML Dashboard",
            format="html",
            title=body.title,
            output_path=str(out_path),
            sha256=sha256_file(out_path),
            size_bytes=out_path.stat().st_size,
            record_count=payload["kpis"]["total_records"],
            inputs_json=json.dumps(source_files),
            created_at=now_iso(),
        )
        session.add(hist)
        session.flush()
        log_activity(session, "reports", f"Exported standalone HTML dashboard ({payload['kpis']['total_records']} records)")
        return _hist_out(hist)
