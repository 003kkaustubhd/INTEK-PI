"""Shared report dataset aggregation built directly from consolidated M3 KPI records."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

ALL_SHEETS: tuple[str, ...] = (
    "Raw_Data",
    "Cleaned_Data",
    "Employee_Summary",
    "Department_Summary",
    "KPI_Analysis",
    "Monthly_Trends",
    "Dashboard_Data",
    "Data_Quality_Report",
)

_MONTH_RE = re.compile(r"^(\d{4}-\d{2})")


@dataclass(frozen=True)
class ReportConfig:
    title: str = "Employee KPI Report"
    branding_text: str = "KPI Intelligence · Local-First Analytics"
    sheets: tuple[str, ...] = ALL_SHEETS
    kpi_filter: tuple[str, ...] = ()
    utf8_bom: bool = True


@dataclass
class RecordInput:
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


@dataclass
class IssueInput:
    severity: str
    code: str
    source_file: str
    source_table: str
    source_row: int
    field: str | None
    raw_value: str | None
    message: str


@dataclass
class ReportDataset:
    raw_rows: list[list[Any]] = field(default_factory=list)
    cleaned_rows: list[list[Any]] = field(default_factory=list)
    employee_summary: list[list[Any]] = field(default_factory=list)
    department_summary: list[list[Any]] = field(default_factory=list)
    kpi_analysis: list[list[Any]] = field(default_factory=list)
    monthly_trends: list[list[Any]] = field(default_factory=list)
    dashboard_kpis: list[list[Any]] = field(default_factory=list)
    quality_rows: list[list[Any]] = field(default_factory=list)
    source_files: list[str] = field(default_factory=list)
    total_records: int = 0
    valid_records: int = 0
    flagged_records: int = 0
    rejected_records: int = 0
    avg_achievement_pct: float | None = None


def _formula_val(kv: dict[str, dict[str, Any]], key: str) -> float | None:
    entry = kv.get(key)
    if entry and entry.get("status") == "ok" and isinstance(entry.get("value"), (int, float)):
        return float(entry["value"])
    return None


def _formula_status(kv: dict[str, dict[str, Any]], key: str) -> str:
    entry = kv.get(key)
    if not entry:
        return ""
    return str(entry.get("status") or "")


def _extract_month(period: str | None) -> str:
    if not period:
        return "(Unspecified)"
    m = _MONTH_RE.match(period.strip())
    return m.group(1) if m else period.strip()


def build_report_dataset(
    records: list[RecordInput],
    issues: list[IssueInput],
    config: ReportConfig | None = None,
) -> ReportDataset:
    """Aggregate consolidated KPI records and quality issues into report-ready tables."""
    cfg = config or ReportConfig()
    kpi_allow = {k.lower() for k in cfg.kpi_filter} if cfg.kpi_filter else None

    ds = ReportDataset()
    sources: set[str] = set()
    all_achs: list[float] = []

    emp_buckets: dict[str, dict[str, Any]] = {}
    dept_buckets: dict[str, dict[str, Any]] = {}
    kpi_buckets: dict[str, dict[str, Any]] = {}
    month_buckets: dict[str, dict[str, Any]] = {}

    for r in records:
        if kpi_allow and (r.kpi_name or "").lower() not in kpi_allow:
            continue
        sources.add(r.source_file)
        ds.total_records += 1
        if r.status == "valid":
            ds.valid_records += 1
        elif r.status == "flagged":
            ds.flagged_records += 1
        else:
            ds.rejected_records += 1

        ach = _formula_val(r.kpi_values, "achievement_pct")
        var = _formula_val(r.kpi_values, "variance")
        vpct = _formula_val(r.kpi_values, "variance_pct")
        ach_status = _formula_status(r.kpi_values, "achievement_pct")

        ds.raw_rows.append([
            r.source_file, r.source_table, r.source_row,
            r.employee_id, r.employee_name, r.department, r.period, r.kpi_name,
            r.target, r.actual, r.unit, r.status, r.rejection_reason,
        ])

        if r.status == "rejected":
            continue

        ds.cleaned_rows.append([
            r.employee_id, r.employee_name, r.canonical_employee_key, r.department,
            r.period, r.kpi_name, r.target, r.actual, r.unit,
            ach, var, vpct, ach_status, r.status,
            r.source_file, r.source_table, r.source_row,
        ])

        if ach is not None:
            all_achs.append(ach)

        # Employee bucket
        ekey = r.canonical_employee_key or "(Unidentified)"
        eb = emp_buckets.get(ekey)
        if eb is None:
            eb = {
                "id": r.employee_id or "",
                "name": r.employee_name or ekey,
                "dept": r.department or "(Unassigned)",
                "count": 0, "target": 0.0, "actual": 0.0, "variance": 0.0,
                "achs": [], "flagged": 0,
            }
            emp_buckets[ekey] = eb
        eb["count"] += 1
        if r.target is not None:
            eb["target"] += r.target
        if r.actual is not None:
            eb["actual"] += r.actual
        if var is not None:
            eb["variance"] += var
        if ach is not None:
            eb["achs"].append(ach)
        if r.status != "valid":
            eb["flagged"] += 1

        # Department bucket
        dkey = r.department or "(Unassigned)"
        db = dept_buckets.get(dkey)
        if db is None:
            db = {"emps": set(), "count": 0, "target": 0.0, "actual": 0.0, "variance": 0.0, "achs": [], "flagged": 0}
            dept_buckets[dkey] = db
        if r.canonical_employee_key:
            db["emps"].add(r.canonical_employee_key)
        db["count"] += 1
        if r.target is not None:
            db["target"] += r.target
        if r.actual is not None:
            db["actual"] += r.actual
        if var is not None:
            db["variance"] += var
        if ach is not None:
            db["achs"].append(ach)
        if r.status != "valid":
            db["flagged"] += 1

        # KPI bucket
        kkey = r.kpi_name or "(Unnamed KPI)"
        kb = kpi_buckets.get(kkey)
        if kb is None:
            kb = {"count": 0, "target": 0.0, "actual": 0.0, "achs": [], "flagged": 0}
            kpi_buckets[kkey] = kb
        kb["count"] += 1
        if r.target is not None:
            kb["target"] += r.target
        if r.actual is not None:
            kb["actual"] += r.actual
        if ach is not None:
            kb["achs"].append(ach)
        if r.status != "valid":
            kb["flagged"] += 1

        # Monthly trends bucket
        mkey = _extract_month(r.period)
        mb = month_buckets.get(mkey)
        if mb is None:
            mb = {"count": 0, "target": 0.0, "actual": 0.0, "variance": 0.0, "achs": []}
            month_buckets[mkey] = mb
        mb["count"] += 1
        if r.target is not None:
            mb["target"] += r.target
        if r.actual is not None:
            mb["actual"] += r.actual
        if var is not None:
            mb["variance"] += var
        if ach is not None:
            mb["achs"].append(ach)

    ds.source_files = sorted(sources)
    ds.avg_achievement_pct = round(sum(all_achs) / len(all_achs), 2) if all_achs else None

    for ekey, eb in sorted(emp_buckets.items()):
        avg_a = round(sum(eb["achs"]) / len(eb["achs"]), 2) if eb["achs"] else None
        ds.employee_summary.append([
            ekey, eb["id"], eb["name"], eb["dept"], eb["count"],
            round(eb["target"], 2), round(eb["actual"], 2), round(eb["variance"], 2),
            avg_a, eb["flagged"],
        ])

    for dkey, db in sorted(dept_buckets.items()):
        avg_a = round(sum(db["achs"]) / len(db["achs"]), 2) if db["achs"] else None
        ds.department_summary.append([
            dkey, len(db["emps"]), db["count"],
            round(db["target"], 2), round(db["actual"], 2), round(db["variance"], 2),
            avg_a, db["flagged"],
        ])

    for kkey, kb in sorted(kpi_buckets.items()):
        achs = kb["achs"]
        ds.kpi_analysis.append([
            kkey, kb["count"], round(kb["target"], 2), round(kb["actual"], 2),
            round(sum(achs) / len(achs), 2) if achs else None,
            round(min(achs), 2) if achs else None,
            round(max(achs), 2) if achs else None,
            kb["flagged"],
        ])

    for mkey, mb in sorted(month_buckets.items()):
        avg_a = round(sum(mb["achs"]) / len(mb["achs"]), 2) if mb["achs"] else None
        ds.monthly_trends.append([
            mkey, mb["count"], round(mb["target"], 2), round(mb["actual"], 2),
            round(mb["variance"], 2), avg_a,
        ])

    for iss in issues:
        ds.quality_rows.append([
            iss.severity, iss.code, iss.source_file, iss.source_table,
            iss.source_row, iss.field, iss.raw_value, iss.message,
        ])

    ds.dashboard_kpis = [
        ["Total Records", ds.total_records],
        ["Valid Records", ds.valid_records],
        ["Flagged Records", ds.flagged_records],
        ["Rejected Records", ds.rejected_records],
        ["Distinct Employees", len(emp_buckets)],
        ["Distinct Departments", len(dept_buckets)],
        ["Average Achievement %", ds.avg_achievement_pct],
        ["Data Quality Issues", len(ds.quality_rows)],
        ["Source Files", len(ds.source_files)],
    ]
    return ds


def record_inputs_from_orm(rows: list[Any]) -> list[RecordInput]:
    return [
        RecordInput(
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


def issue_inputs_from_orm(rows: list[Any]) -> list[IssueInput]:
    return [
        IssueInput(
            severity=i.severity,
            code=i.code,
            source_file=i.source_file,
            source_table=i.source_table,
            source_row=i.source_row,
            field=i.field,
            raw_value=i.raw_value,
            message=i.message,
        )
        for i in rows
    ]
