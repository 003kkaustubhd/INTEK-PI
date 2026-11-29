"""KPI Analytics API: consolidated records with lineage, summaries, and configurable safe formulas."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.analytics.formulas import UnsafeFormulaError, evaluate_formula, parse_and_validate
from app.api.processing import ensure_default_formulas
from app.core.app_settings import log_activity, now_iso
from app.database.models import KpiFormula, KpiRecord

router = APIRouter()

_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")


class KpiRecordOut(BaseModel):
    id: int
    import_id: int
    source_file: str
    source_table: str
    source_row: int
    employee_id: str | None
    employee_name: str | None
    canonical_employee_key: str | None
    department: str | None
    period: str | None
    kpi_name: str | None
    target: float | None
    actual: float | None
    unit: str | None
    status: str
    rejection_reason: str | None
    kpi_values: dict[str, dict[str, Any]]


class GroupSummaryOut(BaseModel):
    key: str
    label: str
    records: int
    avg_achievement_pct: float | None
    total_target: float | None
    total_actual: float | None
    flagged_or_rejected: int


class AnalyticsSummaryOut(BaseModel):
    total_records: int
    valid_records: int
    flagged_records: int
    rejected_records: int
    distinct_employees: int
    distinct_departments: int
    avg_achievement_pct: float | None
    by_department: list[GroupSummaryOut]
    by_employee: list[GroupSummaryOut]
    by_kpi: list[GroupSummaryOut]


class FormulaOut(BaseModel):
    key: str
    label: str
    expression: str
    unit: str | None
    is_default: bool
    enabled: bool


class FormulaUpsertRequest(BaseModel):
    key: str = Field(min_length=2, max_length=41)
    label: str = Field(min_length=1, max_length=80)
    expression: str = Field(min_length=1, max_length=200)
    unit: str | None = Field(default=None, max_length=16)
    enabled: bool = True


def _summarize_groups(groups: dict[str, tuple[str, list[KpiRecord]]]) -> list[GroupSummaryOut]:
    out: list[GroupSummaryOut] = []
    for key, (label, items) in sorted(groups.items()):
        achs: list[float] = []
        t_vals: list[float] = []
        a_vals: list[float] = []
        issues_n = 0
        for r in items:
            if r.status != "valid":
                issues_n += 1
            if r.target is not None:
                t_vals.append(r.target)
            if r.actual is not None:
                a_vals.append(r.actual)
            kv = json.loads(r.kpi_values_json)
            ach = kv.get("achievement_pct")
            if ach and ach.get("status") == "ok" and isinstance(ach.get("value"), (int, float)):
                achs.append(float(ach["value"]))
        out.append(
            GroupSummaryOut(
                key=key,
                label=label,
                records=len(items),
                avg_achievement_pct=round(sum(achs) / len(achs), 2) if achs else None,
                total_target=round(sum(t_vals), 2) if t_vals else None,
                total_actual=round(sum(a_vals), 2) if a_vals else None,
                flagged_or_rejected=issues_n,
            )
        )
    return out


@router.get("/analytics/records", response_model=list[KpiRecordOut])
def list_records(
    request: Request,
    department: str | None = None,
    kpi_name: str | None = None,
    status: str | None = None,
    limit: int = 500,
) -> list[KpiRecordOut]:
    limit = max(1, min(limit, 2000))
    with request.app.state.session_factory() as session:
        stmt = select(KpiRecord).order_by(KpiRecord.id)
        if department:
            stmt = stmt.where(KpiRecord.department == department)
        if kpi_name:
            stmt = stmt.where(KpiRecord.kpi_name == kpi_name)
        if status:
            stmt = stmt.where(KpiRecord.status == status)
        rows = session.scalars(stmt.limit(limit)).all()
        return [
            KpiRecordOut(
                id=r.id,
                import_id=r.import_id,
                source_file=r.source_file,
                source_table=r.source_table,
                source_row=r.source_row,
                employee_id=r.employee_id,
                employee_name=r.employee_name,
                canonical_employee_key=r.canonical_employee_key,
                department=r.department,
                period=r.period,
                kpi_name=r.kpi_name,
                target=r.target,
                actual=r.actual,
                unit=r.unit,
                status=r.status,
                rejection_reason=r.rejection_reason,
                kpi_values=json.loads(r.kpi_values_json),
            )
            for r in rows
        ]


@router.get("/analytics/summary", response_model=AnalyticsSummaryOut)
def get_summary(request: Request) -> AnalyticsSummaryOut:
    with request.app.state.session_factory() as session:
        rows = session.scalars(select(KpiRecord)).all()
        by_dept: dict[str, tuple[str, list[KpiRecord]]] = {}
        by_emp: dict[str, tuple[str, list[KpiRecord]]] = {}
        by_kpi: dict[str, tuple[str, list[KpiRecord]]] = {}
        all_achs: list[float] = []
        valid = flagged = rejected = 0

        for r in rows:
            if r.status == "valid":
                valid += 1
            elif r.status == "flagged":
                flagged += 1
            else:
                rejected += 1

            kv = json.loads(r.kpi_values_json)
            ach = kv.get("achievement_pct")
            if ach and ach.get("status") == "ok" and isinstance(ach.get("value"), (int, float)):
                all_achs.append(float(ach["value"]))

            dept = r.department or "(Unassigned)"
            by_dept.setdefault(dept, (dept, []))[1].append(r)

            ekey = r.canonical_employee_key or "(Unidentified)"
            elabel = f"{r.employee_id} · {r.employee_name}" if r.employee_id and r.employee_name else (r.employee_name or ekey)
            if ekey not in by_emp:
                by_emp[ekey] = (elabel, [])
            by_emp[ekey][1].append(r)

            kpi = r.kpi_name or "(Unnamed KPI)"
            by_kpi.setdefault(kpi, (kpi, []))[1].append(r)

        real_emps = {r.canonical_employee_key for r in rows if r.canonical_employee_key}
        real_depts = {r.department for r in rows if r.department}
        return AnalyticsSummaryOut(
            total_records=len(rows),
            valid_records=valid,
            flagged_records=flagged,
            rejected_records=rejected,
            distinct_employees=len(real_emps),
            distinct_departments=len(real_depts),
            avg_achievement_pct=round(sum(all_achs) / len(all_achs), 2) if all_achs else None,
            by_department=_summarize_groups(by_dept),
            by_employee=_summarize_groups(by_emp),
            by_kpi=_summarize_groups(by_kpi),
        )


@router.get("/analytics/formulas", response_model=list[FormulaOut])
def list_formulas(request: Request) -> list[FormulaOut]:
    with request.app.state.session_factory.begin() as session:
        defs = ensure_default_formulas(session)
        return [
            FormulaOut(
                key=f.key,
                label=f.label,
                expression=f.expression,
                unit=f.unit,
                is_default=f.is_default,
                enabled=f.enabled,
            )
            for f in defs
        ]


@router.post("/analytics/formulas", response_model=FormulaOut)
def upsert_formula(body: FormulaUpsertRequest, request: Request) -> FormulaOut:
    if not _KEY_RE.match(body.key):
        raise HTTPException(400, "Formula key must start with a lowercase letter and contain only a-z, 0-9, and _.")
    try:
        parse_and_validate(body.expression)
    except UnsafeFormulaError as exc:
        raise HTTPException(400, str(exc)) from exc

    with request.app.state.session_factory.begin() as session:
        ensure_default_formulas(session)
        row = session.scalar(select(KpiFormula).where(KpiFormula.key == body.key))
        ts = now_iso()
        if row is None:
            row = KpiFormula(
                key=body.key,
                label=body.label,
                expression=body.expression,
                unit=body.unit,
                is_default=0,
                enabled=1 if body.enabled else 0,
                updated_at=ts,
            )
            session.add(row)
        else:
            row.label = body.label
            row.expression = body.expression
            row.unit = body.unit
            row.enabled = 1 if body.enabled else 0
            row.updated_at = ts

        # Re-evaluate all stored KPI records so analytics reflects the updated formula immediately.
        session.flush()
        active = session.scalars(select(KpiFormula).where(KpiFormula.enabled == 1)).all()
        for rec in session.scalars(select(KpiRecord).where(KpiRecord.status != "rejected")).all():
            rec.kpi_values_json = json.dumps(
                {f.key: evaluate_formula(f.expression, actual=rec.actual, target=rec.target).to_dict() for f in active}
            )

        log_activity(session, "analytics", f"Saved KPI formula '{body.key}'")
        return FormulaOut(
            key=row.key,
            label=row.label,
            expression=row.expression,
            unit=row.unit,
            is_default=bool(row.is_default),
            enabled=bool(row.enabled),
        )


@router.delete("/analytics/formulas/{key}", status_code=204)
def delete_formula(key: str, request: Request) -> None:
    with request.app.state.session_factory.begin() as session:
        row = session.scalar(select(KpiFormula).where(KpiFormula.key == key))
        if row is None:
            raise HTTPException(404, "Formula not found.")
        if row.is_default:
            raise HTTPException(400, "Default formulas cannot be deleted; disable or edit them instead.")
        session.delete(row)
        log_activity(session, "analytics", f"Deleted KPI formula '{key}'")
