"""Reports API: configurable templates, Excel/CSV/PDF generation, and report history."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics.dashboard import build_dashboard_data, records_from_orm
from app.core.app_settings import load_settings, log_activity, now_iso
from app.core.config import resolve_reports_dir
from app.database.models import DataQualityIssueRow, KpiRecord, ReportHistory, ReportTemplate
from app.importers.service import sha256_file
from app.reporting.csv_export import generate_csv_bundle
from app.reporting.data import (
    ALL_SHEETS,
    ReportConfig,
    build_report_dataset,
    issue_inputs_from_orm,
    record_inputs_from_orm,
)
from app.reporting.excel import generate_excel_workbook
from app.reporting.html_dashboard import generate_standalone_html_dashboard
from app.reporting.pdf_report import generate_pdf_report

router = APIRouter()


class ReportTemplateOut(BaseModel):
    id: int
    name: str
    title: str
    branding_text: str
    sheets: list[str]
    kpi_filter: list[str]
    include_bom: bool
    is_default: bool
    updated_at: str


class ReportTemplateUpsert(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=160)
    branding_text: str = Field(default="INTEK-PI · Local-First Analytics", max_length=160)
    sheets: list[str] = Field(default_factory=lambda: list(ALL_SHEETS))
    kpi_filter: list[str] = Field(default_factory=list)
    include_bom: bool = True


class GenerateReportRequest(BaseModel):
    format: Literal["xlsx", "csv", "pdf", "html"]
    template_id: int | None = None
    utf8_bom: bool | None = None


class ReportHistoryOut(BaseModel):
    id: int
    template_id: int | None
    template_name: str
    format: str
    title: str
    output_path: str
    sha256: str
    size_bytes: int
    record_count: int
    inputs: list[str]
    created_at: str


def ensure_default_template(session: Session) -> ReportTemplate:
    existing = session.scalar(select(ReportTemplate).where(ReportTemplate.is_default == 1))
    if existing is not None:
        return existing
    row = ReportTemplate(
        name="Standard KPI Report",
        title="Employee KPI Report",
        branding_text="INTEK-PI · Local-First Analytics",
        sheets_json=json.dumps(list(ALL_SHEETS)),
        kpi_filter_json="[]",
        include_bom=1,
        is_default=1,
        updated_at=now_iso(),
    )
    session.add(row)
    session.flush()
    return row


def _tpl_out(r: ReportTemplate) -> ReportTemplateOut:
    return ReportTemplateOut(
        id=r.id,
        name=r.name,
        title=r.title,
        branding_text=r.branding_text,
        sheets=json.loads(r.sheets_json),
        kpi_filter=json.loads(r.kpi_filter_json),
        include_bom=bool(r.include_bom),
        is_default=bool(r.is_default),
        updated_at=r.updated_at,
    )


def _hist_out(r: ReportHistory) -> ReportHistoryOut:
    return ReportHistoryOut(
        id=r.id,
        template_id=r.template_id,
        template_name=r.template_name,
        format=r.format,
        title=r.title,
        output_path=r.output_path,
        sha256=r.sha256,
        size_bytes=r.size_bytes,
        record_count=r.record_count,
        inputs=json.loads(r.inputs_json),
        created_at=r.created_at,
    )


def _hash_dir(files: list[Path]) -> tuple[str, int]:
    h = hashlib.sha256()
    total = 0
    for p in sorted(files):
        total += p.stat().st_size
        h.update(p.name.encode("utf-8"))
        h.update(sha256_file(p).encode("ascii"))
    return h.hexdigest(), total


@router.get("/reports/templates", response_model=list[ReportTemplateOut])
def list_templates(request: Request) -> list[ReportTemplateOut]:
    with request.app.state.session_factory.begin() as session:
        ensure_default_template(session)
        rows = session.scalars(select(ReportTemplate).order_by(ReportTemplate.is_default.desc(), ReportTemplate.id)).all()
        return [_tpl_out(r) for r in rows]


@router.post("/reports/templates", response_model=ReportTemplateOut)
def upsert_template(body: ReportTemplateUpsert, request: Request) -> ReportTemplateOut:
    invalid = [s for s in body.sheets if s not in ALL_SHEETS]
    if invalid:
        raise HTTPException(400, f"Unknown sheet name(s): {', '.join(invalid)}")
    if not body.sheets:
        raise HTTPException(400, "Select at least one sheet for the template.")

    with request.app.state.session_factory.begin() as session:
        ensure_default_template(session)
        row = session.scalar(select(ReportTemplate).where(ReportTemplate.name == body.name))
        ts = now_iso()
        if row is None:
            row = ReportTemplate(
                name=body.name,
                title=body.title,
                branding_text=body.branding_text,
                sheets_json=json.dumps(body.sheets),
                kpi_filter_json=json.dumps(body.kpi_filter),
                include_bom=1 if body.include_bom else 0,
                is_default=0,
                updated_at=ts,
            )
            session.add(row)
        else:
            row.title = body.title
            row.branding_text = body.branding_text
            row.sheets_json = json.dumps(body.sheets)
            row.kpi_filter_json = json.dumps(body.kpi_filter)
            row.include_bom = 1 if body.include_bom else 0
            row.updated_at = ts
        session.flush()
        log_activity(session, "reports", f"Saved report template '{body.name}'")
        return _tpl_out(row)


@router.delete("/reports/templates/{template_id}", status_code=204)
def delete_template(template_id: int, request: Request) -> None:
    with request.app.state.session_factory.begin() as session:
        row = session.get(ReportTemplate, template_id)
        if row is None:
            raise HTTPException(404, "Template not found.")
        if row.is_default:
            raise HTTPException(400, "The default template cannot be deleted.")
        session.delete(row)
        log_activity(session, "reports", "Deleted a report template")


@router.post("/reports/generate", response_model=ReportHistoryOut)
def generate_report(body: GenerateReportRequest, request: Request) -> ReportHistoryOut:
    with request.app.state.session_factory.begin() as session:
        app_cfg = load_settings(session)
        reports_dir = resolve_reports_dir(request.app.state.settings.data_dir, app_cfg.reports_output_dir)
        reports_dir.mkdir(parents=True, exist_ok=True)
        tpl = session.get(ReportTemplate, body.template_id) if body.template_id else ensure_default_template(session)
        if tpl is None:
            raise HTTPException(404, "Report template not found.")

        rec_rows = session.scalars(select(KpiRecord).order_by(KpiRecord.id)).all()
        if not rec_rows:
            raise HTTPException(409, "No processed KPI records exist yet. Run Data Processing first.")
        iss_rows = session.scalars(select(DataQualityIssueRow).order_by(DataQualityIssueRow.id)).all()

        cfg = ReportConfig(
            title=tpl.title,
            branding_text=tpl.branding_text,
            sheets=tuple(json.loads(tpl.sheets_json)),
            kpi_filter=tuple(json.loads(tpl.kpi_filter_json)),
            utf8_bom=body.utf8_bom if body.utf8_bom is not None else bool(tpl.include_bom),
        )
        dataset = build_report_dataset(record_inputs_from_orm(rec_rows), issue_inputs_from_orm(iss_rows), cfg)

        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%f")
        if body.format == "xlsx":
            out_path = reports_dir / f"kpi_report_{stamp}.xlsx"
            generate_excel_workbook(dataset, out_path, cfg)
            digest, size = sha256_file(out_path), out_path.stat().st_size
        elif body.format == "pdf":
            out_path = reports_dir / f"kpi_summary_{stamp}.pdf"
            generate_pdf_report(dataset, out_path, cfg)
            digest, size = sha256_file(out_path), out_path.stat().st_size
        elif body.format == "html":
            out_path = reports_dir / f"kpi_dashboard_{stamp}.html"
            dash_payload = build_dashboard_data(records_from_orm(rec_rows))
            generate_standalone_html_dashboard(dash_payload, out_path, title=cfg.title)
            digest, size = sha256_file(out_path), out_path.stat().st_size
        else:
            out_path = reports_dir / f"kpi_csv_{stamp}"
            written = generate_csv_bundle(dataset, out_path, cfg)
            digest, size = _hash_dir(written)

        hist = ReportHistory(
            template_id=tpl.id,
            template_name=tpl.name,
            format=body.format,
            title=tpl.title,
            output_path=str(out_path),
            sha256=digest,
            size_bytes=size,
            record_count=dataset.total_records,
            inputs_json=json.dumps(dataset.source_files),
            created_at=now_iso(),
        )
        session.add(hist)
        session.flush()
        log_activity(session, "reports", f"Generated {body.format.upper()} report ({dataset.total_records} records)")
        return _hist_out(hist)


@router.get("/reports/history", response_model=list[ReportHistoryOut])
def list_history(request: Request) -> list[ReportHistoryOut]:
    with request.app.state.session_factory() as session:
        rows = session.scalars(select(ReportHistory).order_by(ReportHistory.id.desc()).limit(200)).all()
        return [_hist_out(r) for r in rows]


@router.delete("/reports/history/{report_id}", status_code=204)
def delete_history(report_id: int, request: Request) -> None:
    with request.app.state.session_factory.begin() as session:
        app_cfg = load_settings(session)
        allowed_roots = [
            resolve_reports_dir(request.app.state.settings.data_dir, app_cfg.reports_output_dir).resolve(),
            request.app.state.settings.reports_dir.resolve(),
            (request.app.state.settings.data_dir / "reports").resolve(),
        ]
        row = session.get(ReportHistory, report_id)
        if row is None:
            raise HTTPException(404, "Report history record not found.")
        target = Path(row.output_path)
        # Only delete generated files that live inside our reports directories.
        try:
            resolved = target.resolve()
            if any(root in resolved.parents for root in allowed_roots):
                if resolved.is_dir():
                    shutil.rmtree(resolved, ignore_errors=True)
                elif resolved.is_file():
                    resolved.unlink(missing_ok=True)
        except OSError:
            pass
        session.delete(row)
        log_activity(session, "reports", "Deleted a generated report")


def count_reports_generated(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(ReportHistory)) or 0
