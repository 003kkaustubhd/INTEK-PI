"""Data processing API: run consolidation, review/approve mapping profiles, inspect cleaning log & quality issues."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.analytics.formulas import DEFAULT_FORMULAS, FormulaDef
from app.core.app_settings import load_settings, log_activity, now_iso
from app.database.models import (
    CleaningLogEntry,
    DataQualityIssueRow,
    ImportedFile,
    KpiFormula,
    KpiRecord,
    MappingProfile,
    MappingReviewRow,
)
from app.importers.service import parse_file
from app.processors.pipeline import ApprovedProfile, TableInput, run_pipeline
from app.processors.schema import CANONICAL_FIELDS

log = logging.getLogger("kpi.processing")
router = APIRouter()


class RunSummaryOut(BaseModel):
    files_scanned: int
    documents_processed: int
    records_total: int
    records_valid: int
    records_flagged: int
    records_rejected: int
    reviews_pending: int
    cleaning_changes: int
    quality_issues: int


class MappingReviewOut(BaseModel):
    id: int
    import_id: int
    source_file: str
    source_table: str
    layout_key: str
    header_row: int
    headers: list[str]
    suggested_mapping: dict[str, str]
    confidences: dict[str, float]
    sample_rows: list[list[Any]]
    status: str
    reason: str


class MappingProfileOut(BaseModel):
    id: int
    layout_key: str
    name: str
    header_row: int
    headers: list[str]
    mapping: dict[str, str]
    approved: bool
    updated_at: str


class ReviewsResponse(BaseModel):
    canonical_fields: list[str]
    reviews: list[MappingReviewOut]
    profiles: list[MappingProfileOut]


class ApproveMappingRequest(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    header_row: int | None = Field(default=None, ge=0, le=50)
    mapping: dict[str, str]


class CleaningLogOut(BaseModel):
    id: int
    source_file: str
    source_table: str
    source_row: int
    field: str
    raw_value: str | None
    cleaned_value: str | None
    rule: str


class QualityIssueOut(BaseModel):
    id: int
    source_file: str
    source_table: str
    source_row: int
    severity: str
    code: str
    field: str | None
    raw_value: str | None
    message: str


def ensure_default_formulas(session: Session) -> list[FormulaDef]:
    """Seed the 3 default KPI formulas once if the table is empty, then return all formulas."""
    rows = session.scalars(select(KpiFormula).order_by(KpiFormula.id)).all()
    if not rows:
        ts = now_iso()
        for f in DEFAULT_FORMULAS:
            session.add(
                KpiFormula(
                    key=f.key,
                    label=f.label,
                    expression=f.expression,
                    unit=f.unit,
                    is_default=1 if f.is_default else 0,
                    enabled=1 if f.enabled else 0,
                    updated_at=ts,
                )
            )
        session.flush()
        rows = session.scalars(select(KpiFormula).order_by(KpiFormula.id)).all()
    return [
        FormulaDef(
            key=r.key,
            label=r.label,
            expression=r.expression,
            unit=r.unit,
            is_default=bool(r.is_default),
            enabled=bool(r.enabled),
        )
        for r in rows
    ]


def execute_processing_run(session: Session, tmp_root: Path) -> RunSummaryOut:
    """Parse all imported files and consolidate them using approved mapping profiles."""
    app_settings = load_settings(session)
    formulas = ensure_default_formulas(session)
    imports = session.scalars(
        select(ImportedFile).where(ImportedFile.status == "imported").order_by(ImportedFile.id)
    ).all()

    profile_rows = session.scalars(select(MappingProfile).where(MappingProfile.approved == 1)).all()
    approved_profiles = {
        p.layout_key: ApprovedProfile(
            layout_key=p.layout_key,
            header_row=p.header_row,
            mapping=json.loads(p.mapping_json),
        )
        for p in profile_rows
    }

    table_inputs: list[TableInput] = []
    for imp in imports:
        p = Path(imp.path)
        if not p.is_file():
            continue
        try:
            parsed = parse_file(p, tmp_root=tmp_root, display_name=imp.display_name)
        except Exception:
            log.warning("Skipping unreadable file during processing run (import_id=%s)", imp.id)
            continue
        for tbl in parsed.tables:
            table_inputs.append(TableInput(import_id=imp.id, source_file=imp.display_name, table=tbl))

    result = run_pipeline(
        table_inputs,
        approved_profiles,
        formulas=formulas,
        confidence_threshold=app_settings.mapping_confidence_threshold,
        auto_accept_mappings=app_settings.auto_accept_mappings,
    )

    ts = now_iso()
    for prof in result.auto_approved_profiles:
        existing = session.scalar(select(MappingProfile).where(MappingProfile.layout_key == prof.layout_key))
        if existing is None:
            rev = next((r for r in result.reviews if r.proposal.layout_key == prof.layout_key), None)
            session.add(
                MappingProfile(
                    layout_key=prof.layout_key,
                    name=f"{rev.source_file} / {rev.source_table}" if rev else prof.layout_key,
                    header_row=prof.header_row,
                    headers_json=json.dumps(rev.proposal.headers if rev else []),
                    mapping_json=json.dumps(prof.mapping),
                    confidence_json=json.dumps(rev.proposal.confidences if rev else {}),
                    approved=1,
                    created_at=ts,
                    updated_at=ts,
                )
            )

    # Replace previous run outputs atomically (idempotent consolidation).
    session.execute(delete(KpiRecord))
    session.execute(delete(CleaningLogEntry))
    session.execute(delete(DataQualityIssueRow))

    # Upsert mapping reviews by (import_id, source_table) so review IDs stay stable across re-runs.
    existing_revs = {
        (r.import_id, r.source_table): r
        for r in session.scalars(select(MappingReviewRow)).all()
    }
    active_rev_keys: set[tuple[int, str]] = set()

    if not app_settings.no_retention_mode:
        for rec in result.records:
            session.add(
                KpiRecord(
                    import_id=rec.import_id,
                    source_file=rec.source_file,
                    source_table=rec.source_table,
                    source_row=rec.source_row,
                    employee_id=rec.employee_id,
                    employee_name=rec.employee_name,
                    canonical_employee_key=rec.canonical_employee_key,
                    department=rec.department,
                    period=rec.period,
                    kpi_name=rec.kpi_name,
                    target=rec.target,
                    actual=rec.actual,
                    unit=rec.unit,
                    status=rec.status,
                    rejection_reason=rec.rejection_reason,
                    kpi_values_json=json.dumps(rec.kpi_values),
                )
            )
        for ch in result.cleaning_changes:
            session.add(
                CleaningLogEntry(
                    import_id=ch.import_id,
                    source_file=ch.source_file,
                    source_table=ch.source_table,
                    source_row=ch.source_row,
                    field=ch.field,
                    raw_value=ch.raw_value,
                    cleaned_value=ch.cleaned_value,
                    rule=ch.rule,
                )
            )
        for iss in result.issues:
            session.add(
                DataQualityIssueRow(
                    import_id=iss.import_id,
                    source_file=iss.source_file,
                    source_table=iss.source_table,
                    source_row=iss.source_row,
                    severity=iss.severity,
                    code=iss.code,
                    field=iss.field,
                    raw_value=iss.raw_value,
                    message=iss.message,
                )
            )
    for rev in result.reviews:
        key = (rev.import_id, rev.source_table)
        active_rev_keys.add(key)
        sample_json = "[]" if app_settings.no_retention_mode else json.dumps(rev.proposal.sample_rows)
        row = existing_revs.get(key)
        if row is None:
            session.add(
                MappingReviewRow(
                    import_id=rev.import_id,
                    source_file=rev.source_file,
                    source_table=rev.source_table,
                    layout_key=rev.proposal.layout_key,
                    header_row=rev.proposal.header_row,
                    headers_json=json.dumps(rev.proposal.headers),
                    suggested_mapping_json=json.dumps(rev.proposal.mapping),
                    confidence_json=json.dumps(rev.proposal.confidences),
                    sample_rows_json=sample_json,
                    status=rev.status,
                    reason=rev.proposal.reason,
                )
            )
        else:
            row.source_file = rev.source_file
            row.layout_key = rev.proposal.layout_key
            row.header_row = rev.proposal.header_row
            row.headers_json = json.dumps(rev.proposal.headers)
            row.suggested_mapping_json = json.dumps(rev.proposal.mapping)
            row.confidence_json = json.dumps(rev.proposal.confidences)
            row.sample_rows_json = sample_json
            row.status = rev.status
            row.reason = rev.proposal.reason

    for key, stale in existing_revs.items():
        if key not in active_rev_keys:
            session.delete(stale)

    if app_settings.no_retention_mode and not app_settings.record_file_hashes:
        session.execute(delete(ImportedFile))

    pending = sum(1 for r in result.reviews if r.status == "needs_review")
    valid = sum(1 for r in result.records if r.status == "valid")
    flagged = sum(1 for r in result.records if r.status == "flagged")
    rejected = sum(1 for r in result.records if r.status == "rejected")
    if not (app_settings.no_retention_mode and not app_settings.record_job_history):
        log_activity(
            session,
            "processing",
            f"Processed {len(result.processed_import_ids)} document(s): {len(result.records)} record(s), {pending} layout(s) awaiting review",
        )
    session.flush()
    return RunSummaryOut(
        files_scanned=len(imports),
        documents_processed=len(result.processed_import_ids),
        records_total=len(result.records),
        records_valid=valid,
        records_flagged=flagged,
        records_rejected=rejected,
        reviews_pending=pending,
        cleaning_changes=len(result.cleaning_changes),
        quality_issues=len(result.issues),
    )


@router.post("/processing/run", response_model=RunSummaryOut)
def run_processing(request: Request) -> RunSummaryOut:
    tmp_root = request.app.state.settings.data_dir / "tmp"
    with request.app.state.session_factory.begin() as session:
        return execute_processing_run(session, tmp_root)


@router.get("/processing/reviews", response_model=ReviewsResponse)
def list_reviews(request: Request) -> ReviewsResponse:
    with request.app.state.session_factory() as session:
        revs = session.scalars(select(MappingReviewRow).order_by(MappingReviewRow.id)).all()
        profs = session.scalars(select(MappingProfile).order_by(MappingProfile.updated_at.desc())).all()
        return ReviewsResponse(
            canonical_fields=list(CANONICAL_FIELDS),
            reviews=[
                MappingReviewOut(
                    id=r.id,
                    import_id=r.import_id,
                    source_file=r.source_file,
                    source_table=r.source_table,
                    layout_key=r.layout_key,
                    header_row=r.header_row,
                    headers=json.loads(r.headers_json),
                    suggested_mapping=json.loads(r.suggested_mapping_json),
                    confidences=json.loads(r.confidence_json),
                    sample_rows=json.loads(r.sample_rows_json),
                    status=r.status,
                    reason=r.reason,
                )
                for r in revs
            ],
            profiles=[
                MappingProfileOut(
                    id=p.id,
                    layout_key=p.layout_key,
                    name=p.name,
                    header_row=p.header_row,
                    headers=json.loads(p.headers_json),
                    mapping=json.loads(p.mapping_json),
                    approved=bool(p.approved),
                    updated_at=p.updated_at,
                )
                for p in profs
            ],
        )


@router.post("/processing/reviews/{review_id}/approve", response_model=RunSummaryOut)
def approve_review(review_id: int, body: ApproveMappingRequest, request: Request) -> RunSummaryOut:
    # Validate canonical field names
    allowed = set(CANONICAL_FIELDS)
    cleaned_mapping: dict[str, str] = {}
    used_fields: set[str] = set()
    for col_idx, field_name in body.mapping.items():
        if not field_name:
            continue
        if field_name not in allowed:
            raise HTTPException(400, f"Unknown canonical field: '{field_name}'.")
        if field_name in used_fields:
            raise HTTPException(400, f"Canonical field '{field_name}' cannot be mapped to more than one column.")
        used_fields.add(field_name)
        cleaned_mapping[str(col_idx)] = field_name

    if not cleaned_mapping:
        raise HTTPException(400, "At least one column must be mapped before approving.")

    tmp_root = request.app.state.settings.data_dir / "tmp"
    with request.app.state.session_factory.begin() as session:
        rev = session.get(MappingReviewRow, review_id)
        if rev is None:
            raise HTTPException(404, "Mapping review item not found.")

        ts = now_iso()
        header_row = body.header_row if body.header_row is not None else rev.header_row
        prof = session.scalar(select(MappingProfile).where(MappingProfile.layout_key == rev.layout_key))
        if prof is None:
            session.add(
                MappingProfile(
                    layout_key=rev.layout_key,
                    name=body.name or f"{rev.source_file} / {rev.source_table}",
                    header_row=header_row,
                    headers_json=rev.headers_json,
                    mapping_json=json.dumps(cleaned_mapping),
                    confidence_json=rev.confidence_json,
                    approved=1,
                    created_at=ts,
                    updated_at=ts,
                )
            )
        else:
            prof.name = body.name or prof.name
            prof.header_row = header_row
            prof.mapping_json = json.dumps(cleaned_mapping)
            prof.approved = 1
            prof.updated_at = ts

        log_activity(session, "mapping", f"Approved mapping profile for layout {rev.layout_key[:8]}")
        approved_layout_key = rev.layout_key
        session.flush()
        summary = execute_processing_run(session, tmp_root)

    # M7: automatically reprocess any quarantined automation runs waiting on this layout
    from app.scheduler.orchestrator import reprocess_quarantined_for_layout

    reprocess_quarantined_for_layout(
        request.app.state.session_factory,
        request.app.state.settings.data_dir,
        approved_layout_key,
        gmail_service=getattr(request.app.state, "gmail_service", None),
    )
    return summary


@router.get("/processing/cleaning-log", response_model=list[CleaningLogOut])
def get_cleaning_log(request: Request, limit: int = 200) -> list[CleaningLogOut]:
    limit = max(1, min(limit, 1000))
    with request.app.state.session_factory() as session:
        rows = session.scalars(select(CleaningLogEntry).order_by(CleaningLogEntry.id).limit(limit)).all()
        return [
            CleaningLogOut(
                id=r.id,
                source_file=r.source_file,
                source_table=r.source_table,
                source_row=r.source_row,
                field=r.field,
                raw_value=r.raw_value,
                cleaned_value=r.cleaned_value,
                rule=r.rule,
            )
            for r in rows
        ]


@router.get("/processing/issues", response_model=list[QualityIssueOut])
def get_quality_issues(request: Request, severity: str | None = None, code: str | None = None, limit: int = 500) -> list[QualityIssueOut]:
    limit = max(1, min(limit, 2000))
    with request.app.state.session_factory() as session:
        stmt = select(DataQualityIssueRow).order_by(DataQualityIssueRow.id)
        if severity:
            stmt = stmt.where(DataQualityIssueRow.severity == severity)
        if code:
            stmt = stmt.where(DataQualityIssueRow.code == code)
        rows = session.scalars(stmt.limit(limit)).all()
        return [
            QualityIssueOut(
                id=r.id,
                source_file=r.source_file,
                source_table=r.source_table,
                source_row=r.source_row,
                severity=r.severity,
                code=r.code,
                field=r.field,
                raw_value=r.raw_value,
                message=r.message,
            )
            for r in rows
        ]


def count_processed_documents(session: Session) -> int:
    return session.scalar(select(func.count(func.distinct(KpiRecord.import_id)))) or 0
