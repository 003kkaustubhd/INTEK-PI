"""Consolidation pipeline: mapping profiles -> extraction & cleaning -> identity -> validation -> formulas."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.analytics.formulas import DEFAULT_FORMULAS, FormulaDef, evaluate_formula
from app.importers.base import Cell, ParsedTable
from app.processors.cleaning import (
    clean_text,
    clean_unit,
    record_change,
    try_parse_date,
    try_parse_number,
)
from app.processors.identity import resolve_identities
from app.processors.mapping import MappingProposal, detect_table_mapping
from app.processors.schema import CanonicalRecord, CleaningChange, DataQualityIssue
from app.processors.validation import validate_records


@dataclass
class ApprovedProfile:
    layout_key: str
    header_row: int
    mapping: dict[str, str]  # col_idx_str -> canonical_field


@dataclass
class TableInput:
    import_id: int
    source_file: str
    table: ParsedTable


@dataclass
class ReviewItem:
    import_id: int
    source_file: str
    source_table: str
    proposal: MappingProposal
    status: str  # "needs_review" | "approved" | "skipped_non_kpi"


@dataclass
class PipelineResult:
    records: list[CanonicalRecord] = field(default_factory=list)
    cleaning_changes: list[CleaningChange] = field(default_factory=list)
    issues: list[DataQualityIssue] = field(default_factory=list)
    reviews: list[ReviewItem] = field(default_factory=list)
    processed_import_ids: set[int] = field(default_factory=set)
    auto_approved_profiles: list[ApprovedProfile] = field(default_factory=list)


def _extract_reference_employees(
    table: ParsedTable,
    proposal: MappingProposal,
) -> list[tuple[str, str | None, str | None]]:
    """Extract (employee_id, employee_name, department) from non-KPI employee directory tables."""
    inv = {v: int(k) for k, v in proposal.mapping.items()}
    if "employee_id" not in inv:
        return []
    out: list[tuple[str, str | None, str | None]] = []
    for row in table.rows[proposal.header_row + 1 :]:
        eid_raw = row[inv["employee_id"]] if inv["employee_id"] < len(row) else None
        eid, _ = clean_text(eid_raw, uppercase=True)
        if not eid:
            continue
        ename = None
        if "employee_name" in inv and inv["employee_name"] < len(row):
            ename, _ = clean_text(row[inv["employee_name"]])
        dept = None
        if "department" in inv and inv["department"] < len(row):
            dept, _ = clean_text(row[inv["department"]])
        out.append((eid, ename, dept))
    return out


def _extract_table_rows(
    item: TableInput,
    header_row: int,
    headers: list[str],
    mapping: dict[str, str],
    records: list[CanonicalRecord],
    changes: list[CleaningChange],
    issues: list[DataQualityIssue],
) -> None:
    inv = {field_name: int(col_str) for col_str, field_name in mapping.items()}
    default_kpi = headers[inv["actual"]] if "actual" in inv and inv["actual"] < len(headers) else (
        headers[inv["target"]] if "target" in inv and inv["target"] < len(headers) else item.table.name
    )

    def cell(row: list[Cell], field_name: str) -> Cell:
        idx = inv.get(field_name)
        if idx is None or idx >= len(row):
            return None
        return row[idx]

    for row_idx, row in enumerate(item.table.rows[header_row + 1 :], start=header_row + 2):
        # Skip completely blank rows (all cells None or empty string)
        if all(c is None or str(c).strip() == "" for c in row):
            continue

        rec = CanonicalRecord(
            import_id=item.import_id,
            source_file=item.source_file,
            source_table=item.table.name,
            source_row=row_idx,
        )

        # employee_id
        raw_eid = cell(row, "employee_id")
        rec.employee_id, rule = clean_text(raw_eid, uppercase=True)
        record_change(changes, import_id=item.import_id, source_file=item.source_file,
                      source_table=item.table.name, source_row=row_idx, field="employee_id",
                      raw=raw_eid, cleaned=rec.employee_id, rule=rule)

        # employee_name
        raw_name = cell(row, "employee_name")
        rec.employee_name, rule = clean_text(raw_name)
        record_change(changes, import_id=item.import_id, source_file=item.source_file,
                      source_table=item.table.name, source_row=row_idx, field="employee_name",
                      raw=raw_name, cleaned=rec.employee_name, rule=rule)

        # department
        raw_dept = cell(row, "department")
        rec.department, rule = clean_text(raw_dept)
        record_change(changes, import_id=item.import_id, source_file=item.source_file,
                      source_table=item.table.name, source_row=row_idx, field="department",
                      raw=raw_dept, cleaned=rec.department, rule=rule)

        # kpi_name
        raw_kpi = cell(row, "kpi_name")
        rec.kpi_name, rule = clean_text(raw_kpi)
        record_change(changes, import_id=item.import_id, source_file=item.source_file,
                      source_table=item.table.name, source_row=row_idx, field="kpi_name",
                      raw=raw_kpi, cleaned=rec.kpi_name, rule=rule)
        if rec.kpi_name is None:
            rec.kpi_name = default_kpi

        # period / date
        raw_period = cell(row, "period")
        if raw_period is not None and str(raw_period).strip() != "":
            parsed_date = try_parse_date(raw_period)
            if parsed_date is not None:
                rec.period, rule = parsed_date
                record_change(changes, import_id=item.import_id, source_file=item.source_file,
                              source_table=item.table.name, source_row=row_idx, field="period",
                              raw=raw_period, cleaned=rec.period, rule=rule)
            else:
                cleaned_p, sentinel_rule = clean_text(raw_period)
                if cleaned_p is None:
                    record_change(changes, import_id=item.import_id, source_file=item.source_file,
                                  source_table=item.table.name, source_row=row_idx, field="period",
                                  raw=raw_period, cleaned=None, rule=sentinel_rule)
                else:
                    rec.status = "flagged"
                    issues.append(
                        DataQualityIssue(
                            import_id=item.import_id,
                            source_file=item.source_file,
                            source_table=item.table.name,
                            source_row=row_idx,
                            severity="warning",
                            code="INVALID_DATE",
                            field="period",
                            raw_value=str(raw_period),
                            message=f"Could not parse date/period '{raw_period}'.",
                        )
                    )

        # unit (explicit column first)
        raw_unit = cell(row, "unit")
        rec.unit, rule = clean_unit(raw_unit)
        record_change(changes, import_id=item.import_id, source_file=item.source_file,
                      source_table=item.table.name, source_row=row_idx, field="unit",
                      raw=raw_unit, cleaned=rec.unit, rule=rule)

        # target & actual
        for num_field in ("target", "actual"):
            raw_val = cell(row, num_field)
            if raw_val is None or str(raw_val).strip() == "":
                continue
            parsed_num = try_parse_number(raw_val)
            if parsed_num is not None:
                val, extracted_unit, num_rule = parsed_num
                setattr(rec, num_field, val)
                record_change(changes, import_id=item.import_id, source_file=item.source_file,
                              source_table=item.table.name, source_row=row_idx, field=num_field,
                              raw=raw_val, cleaned=val, rule=num_rule)
                if extracted_unit and not rec.unit:
                    rec.unit = extracted_unit
                    record_change(changes, import_id=item.import_id, source_file=item.source_file,
                                  source_table=item.table.name, source_row=row_idx, field="unit",
                                  raw=raw_val, cleaned=extracted_unit, rule="extract_unit")
            else:
                cleaned_s, sentinel_rule = clean_text(raw_val)
                if cleaned_s is None:
                    record_change(changes, import_id=item.import_id, source_file=item.source_file,
                                  source_table=item.table.name, source_row=row_idx, field=num_field,
                                  raw=raw_val, cleaned=None, rule=sentinel_rule)
                else:
                    rec.status = "flagged"
                    issues.append(
                        DataQualityIssue(
                            import_id=item.import_id,
                            source_file=item.source_file,
                            source_table=item.table.name,
                            source_row=row_idx,
                            severity="error",
                            code="INVALID_NUMBER",
                            field=num_field,
                            raw_value=str(raw_val),
                            message=f"Could not parse numeric value '{raw_val}' in '{num_field}'.",
                        )
                    )

        records.append(rec)


def run_pipeline(
    tables: list[TableInput],
    approved_profiles: dict[str, ApprovedProfile],
    *,
    formulas: list[FormulaDef] | None = None,
    confidence_threshold: float = 0.80,
    auto_accept_mappings: bool = False,
) -> PipelineResult:
    """Run the full M3 consolidation pipeline over a set of parsed tables."""
    out = PipelineResult()
    active_formulas = [f for f in (formulas if formulas is not None else list(DEFAULT_FORMULAS)) if f.enabled]
    reference_employees: list[tuple[str, str | None, str | None]] = []

    for item in tables:
        proposal = detect_table_mapping(item.table)
        if not proposal.is_kpi_table:
            # Check if it's an employee directory table (e.g. SQLite `employees`) to enrich identity resolution.
            reference_employees.extend(_extract_reference_employees(item.table, proposal))
            out.reviews.append(ReviewItem(item.import_id, item.source_file, item.table.name, proposal, "skipped_non_kpi"))
            continue

        profile = approved_profiles.get(proposal.layout_key)
        if profile is not None:
            out.reviews.append(ReviewItem(item.import_id, item.source_file, item.table.name, proposal, "approved"))
            _extract_table_rows(
                item, profile.header_row, proposal.headers, profile.mapping,
                out.records, out.cleaning_changes, out.issues,
            )
            out.processed_import_ids.add(item.import_id)
            continue

        # New layout: only auto-accept if explicitly enabled AND every mapped column meets threshold.
        if auto_accept_mappings and proposal.mapping and proposal.min_confidence >= confidence_threshold:
            new_profile = ApprovedProfile(
                layout_key=proposal.layout_key,
                header_row=proposal.header_row,
                mapping=dict(proposal.mapping),
            )
            approved_profiles[proposal.layout_key] = new_profile
            out.auto_approved_profiles.append(new_profile)
            out.reviews.append(ReviewItem(item.import_id, item.source_file, item.table.name, proposal, "approved"))
            _extract_table_rows(
                item, new_profile.header_row, proposal.headers, new_profile.mapping,
                out.records, out.cleaning_changes, out.issues,
            )
            out.processed_import_ids.add(item.import_id)
            continue

        # Never guess: flag for one-time user review.
        out.reviews.append(ReviewItem(item.import_id, item.source_file, item.table.name, proposal, "needs_review"))

    # Cross-file identity resolution, validation, and KPI formula evaluation.
    resolve_identities(out.records, out.issues, reference_employees=reference_employees)
    validate_records(out.records, out.issues)
    for rec in out.records:
        if rec.status == "rejected":
            continue
        for f in active_formulas:
            res = evaluate_formula(f.expression, actual=rec.actual, target=rec.target)
            rec.kpi_values[f.key] = res.to_dict()

    return out
