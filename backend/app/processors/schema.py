"""Canonical KPI schema and shared processor dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

CANONICAL_FIELDS: tuple[str, ...] = (
    "employee_id",
    "employee_name",
    "department",
    "period",
    "kpi_name",
    "target",
    "actual",
    "unit",
)

RecordStatus = Literal["valid", "flagged", "rejected"]
IssueSeverity = Literal["error", "warning", "info"]


@dataclass
class CleaningChange:
    import_id: int
    source_file: str
    source_table: str
    source_row: int
    field: str
    raw_value: str | None
    cleaned_value: str | None
    rule: str


@dataclass
class DataQualityIssue:
    import_id: int
    source_file: str
    source_table: str
    source_row: int
    severity: IssueSeverity
    code: str
    field: str | None
    raw_value: str | None
    message: str


@dataclass
class CanonicalRecord:
    import_id: int
    source_file: str
    source_table: str
    source_row: int
    employee_id: str | None = None
    employee_name: str | None = None
    canonical_employee_key: str | None = None
    department: str | None = None
    period: str | None = None
    kpi_name: str | None = None
    target: float | None = None
    actual: float | None = None
    unit: str | None = None
    status: RecordStatus = "valid"
    rejection_reason: str | None = None
    kpi_values: dict[str, dict[str, Any]] = field(default_factory=dict)
