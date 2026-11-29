"""Destination interface, payload anonymization/exclusion, preview builder, and registry (M8A).

Adding a new export destination (e.g. Power BI Service, Tableau Cloud) requires only:
1. Subclassing `ExportDestination` with metadata + `validate_config`, `test_connection`, `preview`, `export`, `status`.
2. Registering an instance in `DestinationRegistry`.
The dropdown, preview dialog, approval queue, and audit log pick it up automatically.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.reporting.data import ReportDataset
from app.reporting.excel import (
    CLEANED_HEADERS,
    DEPT_HEADERS,
    EMP_HEADERS,
    KPI_HEADERS,
    MONTH_HEADERS,
    QUALITY_HEADERS,
)

DEFAULT_CLOUD_TABLES: tuple[str, ...] = ("department_summary", "kpi_analysis", "monthly_trends")
ALL_EXPORT_TABLES: tuple[str, ...] = (
    "department_summary",
    "kpi_analysis",
    "monthly_trends",
    "employee_summary",
    "cleaned_data",
    "data_quality",
)
IDENTIFIER_FIELDS: frozenset[str] = frozenset(
    {"Employee ID", "Employee Name", "Employee Key", "employee_id", "employee_name", "employee_key"}
)


@dataclass(frozen=True)
class DestinationMeta:
    id: str
    name: str
    description: str
    group: Literal["local", "cloud"]
    requires_internet: bool
    requires_approval: bool
    auth_type: Literal["none", "google_oauth"]
    supports_delete: bool = False
    supports_live_refresh: bool = False


@dataclass(frozen=True)
class DestinationStatus:
    available: bool
    reason: str | None = None
    connected: bool = False
    account_email: str | None = None


@dataclass(frozen=True)
class TablePayload:
    name: str
    columns: list[str]
    rows: list[list[Any]]


@dataclass(frozen=True)
class TablePreview:
    name: str
    columns: list[str]
    row_count: int
    sample_rows: list[list[Any]]


@dataclass(frozen=True)
class ExportPreview:
    destination_id: str
    destination_name: str
    group: Literal["local", "cloud"]
    requires_approval: bool
    target_summary: str
    remote_storage_note: str
    tables: list[TablePreview]
    total_rows: int
    fields_included: list[str]
    excluded_fields: list[str]
    anonymize_mode: str
    payload_hash: str


@dataclass(frozen=True)
class ExportResult:
    destination_id: str
    status: Literal["published", "exported", "failed"]
    remote_id: str | None = None
    remote_url: str | None = None
    looker_url: str | None = None
    local_paths: list[str] = field(default_factory=list)
    row_count: int = 0
    payload_hash: str | None = None
    error_message: str | None = None


def _pseudonym(value: Any) -> str:
    if value is None or str(value).strip() == "":
        return ""
    digest = hashlib.sha256(f"intek-pi-pseudo:{value}".encode("utf-8")).hexdigest()[:8].upper()
    return f"EMP-{digest}"


def build_raw_table_map(dataset: ReportDataset) -> dict[str, TablePayload]:
    """Map canonical export table names to (columns, rows) from a ReportDataset."""
    return {
        "department_summary": TablePayload("department_summary", list(DEPT_HEADERS), [list(r) for r in dataset.department_summary]),
        "kpi_analysis": TablePayload("kpi_analysis", list(KPI_HEADERS), [list(r) for r in dataset.kpi_analysis]),
        "monthly_trends": TablePayload("monthly_trends", list(MONTH_HEADERS), [list(r) for r in dataset.monthly_trends]),
        "employee_summary": TablePayload("employee_summary", list(EMP_HEADERS), [list(r) for r in dataset.employee_summary]),
        "cleaned_data": TablePayload("cleaned_data", list(CLEANED_HEADERS), [list(r) for r in dataset.cleaned_rows]),
        "data_quality": TablePayload("data_quality", list(QUALITY_HEADERS), [list(r) for r in dataset.quality_rows]),
    }


def prepare_export_tables(
    dataset: ReportDataset,
    *,
    table_names: list[str] | None = None,
    excluded_fields: list[str] | None = None,
    anonymize_mode: str = "none",
) -> tuple[list[TablePayload], str]:
    """Apply table selection, field-level exclusion, and optional anonymization/pseudonymization.

    Returns (prepared_tables, payload_sha256).
    """
    raw_map = build_raw_table_map(dataset)
    chosen = [t for t in (table_names or list(DEFAULT_CLOUD_TABLES)) if t in raw_map]
    if not chosen:
        chosen = list(DEFAULT_CLOUD_TABLES)

    excl_lower = {f.strip().lower() for f in (excluded_fields or []) if f and f.strip()}
    mode = (anonymize_mode or "none").lower()

    prepared: list[TablePayload] = []
    hasher = hashlib.sha256()

    for tname in chosen:
        src = raw_map[tname]
        keep_indices: list[int] = []
        out_cols: list[str] = []
        id_indices: set[int] = set()

        for idx, col in enumerate(src.columns):
            if col.lower() in excl_lower:
                continue
            if mode == "anonymize" and col in IDENTIFIER_FIELDS:
                # Anonymize strips employee identifier columns completely
                continue
            out_pos = len(out_cols)
            keep_indices.append(idx)
            out_cols.append(col)
            if mode == "pseudonymize" and col in IDENTIFIER_FIELDS:
                id_indices.add(out_pos)

        out_rows: list[list[Any]] = []
        for row in src.rows:
            new_row: list[Any] = []
            for out_pos, src_idx in enumerate(keep_indices):
                val = row[src_idx] if src_idx < len(row) else None
                if out_pos in id_indices:
                    val = _pseudonym(val)
                new_row.append(val)
            out_rows.append(new_row)

        prepared.append(TablePayload(name=tname, columns=out_cols, rows=out_rows))
        hasher.update(json.dumps({"name": tname, "columns": out_cols, "rows": out_rows}, default=str).encode("utf-8"))

    return prepared, hasher.hexdigest()


def build_preview_from_tables(
    meta: DestinationMeta,
    tables: list[TablePayload],
    payload_hash: str,
    *,
    target_summary: str,
    remote_storage_note: str,
    excluded_fields: list[str],
    anonymize_mode: str,
) -> ExportPreview:
    all_fields: list[str] = []
    seen_f: set[str] = set()
    t_previews: list[TablePreview] = []
    total_rows = 0
    for t in tables:
        total_rows += len(t.rows)
        for c in t.columns:
            if c not in seen_f:
                seen_f.add(c)
                all_fields.append(c)
        t_previews.append(
            TablePreview(
                name=t.name,
                columns=list(t.columns),
                row_count=len(t.rows),
                sample_rows=[list(r) for r in t.rows[:5]],
            )
        )
    return ExportPreview(
        destination_id=meta.id,
        destination_name=meta.name,
        group=meta.group,
        requires_approval=meta.requires_approval,
        target_summary=target_summary,
        remote_storage_note=remote_storage_note,
        tables=t_previews,
        total_rows=total_rows,
        fields_included=all_fields,
        excluded_fields=list(excluded_fields),
        anonymize_mode=anonymize_mode,
        payload_hash=payload_hash,
    )


class ExportDestination(ABC):
    """Base contract for every pluggable export destination."""

    meta: DestinationMeta

    @abstractmethod
    def validate_config(self, config: dict[str, Any]) -> list[str]:
        """Return a list of validation error messages (empty if valid)."""

    @abstractmethod
    def status(self, *, offline_mode: bool) -> DestinationStatus:
        """Return live availability (never sends data)."""

    @abstractmethod
    def test_connection(self, config: dict[str, Any], *, offline_mode: bool) -> tuple[bool, str]:
        """Verify destination reachability/configuration."""

    @abstractmethod
    def preview(
        self,
        dataset: ReportDataset,
        config: dict[str, Any],
        *,
        table_names: list[str] | None = None,
        excluded_fields: list[str] | None = None,
        anonymize_mode: str = "none",
    ) -> ExportPreview:
        """Build an exact preview of what will be written/sent."""

    @abstractmethod
    def export(
        self,
        dataset: ReportDataset,
        config: dict[str, Any],
        *,
        data_dir: Path,
        offline_mode: bool,
        table_names: list[str] | None = None,
        excluded_fields: list[str] | None = None,
        anonymize_mode: str = "none",
        existing_remote_id: str | None = None,
    ) -> ExportResult:
        """Execute the export idempotently."""

    def delete_remote(self, remote_id: str, config: dict[str, Any], *, offline_mode: bool) -> tuple[bool, str]:
        return False, f"{self.meta.name} does not support remote deletion."


class DestinationRegistry:
    """Registry feeding the 'Export to' dropdown and lookup by destination_id."""

    def __init__(self) -> None:
        self._items: dict[str, ExportDestination] = {}

    def register(self, destination: ExportDestination) -> None:
        self._items[destination.meta.id] = destination

    def get(self, destination_id: str) -> ExportDestination | None:
        return self._items.get(destination_id)

    def list_all(self) -> list[ExportDestination]:
        # Local first, then Cloud, preserving registration order within each group
        locals_list = [d for d in self._items.values() if d.meta.group == "local"]
        clouds_list = [d for d in self._items.values() if d.meta.group == "cloud"]
        return locals_list + clouds_list
