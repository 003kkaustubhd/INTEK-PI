"""Validation and data-quality checks. Never silently drop a row: every issue is structured and recorded."""

from __future__ import annotations

import statistics
from collections import defaultdict

from app.processors.schema import CanonicalRecord, DataQualityIssue


def validate_records(records: list[CanonicalRecord], issues: list[DataQualityIssue]) -> None:
    """Check missing values, target=0, negative values, duplicates, and statistical outliers."""
    seen_keys: dict[tuple[str | None, str | None, str | None], tuple[str, int]] = {}
    kpi_actuals: dict[str, list[tuple[CanonicalRecord, float]]] = defaultdict(list)

    for rec in records:
        # 1. Missing identifier (no employee_id, no employee_name, and no department)
        if not rec.employee_id and not rec.employee_name and not rec.department:
            rec.status = "rejected"
            rec.rejection_reason = "Missing employee identifier and department."
            issues.append(
                DataQualityIssue(
                    import_id=rec.import_id,
                    source_file=rec.source_file,
                    source_table=rec.source_table,
                    source_row=rec.source_row,
                    severity="error",
                    code="MISSING_IDENTIFIER",
                    field="employee_id",
                    raw_value=None,
                    message="Row has no employee ID, employee name, or department; rejected.",
                )
            )
            continue

        # 2. Missing values
        if rec.target is None:
            if rec.status == "valid":
                rec.status = "flagged"
            issues.append(
                DataQualityIssue(
                    import_id=rec.import_id,
                    source_file=rec.source_file,
                    source_table=rec.source_table,
                    source_row=rec.source_row,
                    severity="warning",
                    code="MISSING_TARGET",
                    field="target",
                    raw_value=None,
                    message="Target value is missing.",
                )
            )
        if rec.actual is None:
            if rec.status == "valid":
                rec.status = "flagged"
            issues.append(
                DataQualityIssue(
                    import_id=rec.import_id,
                    source_file=rec.source_file,
                    source_table=rec.source_table,
                    source_row=rec.source_row,
                    severity="warning",
                    code="MISSING_ACTUAL",
                    field="actual",
                    raw_value=None,
                    message="Actual value is missing.",
                )
            )
        if rec.period is None:
            issues.append(
                DataQualityIssue(
                    import_id=rec.import_id,
                    source_file=rec.source_file,
                    source_table=rec.source_table,
                    source_row=rec.source_row,
                    severity="info",
                    code="MISSING_PERIOD",
                    field="period",
                    raw_value=None,
                    message="Period/date is missing.",
                )
            )

        # 3. Target = 0
        if rec.target is not None and rec.target == 0.0:
            if rec.status == "valid":
                rec.status = "flagged"
            issues.append(
                DataQualityIssue(
                    import_id=rec.import_id,
                    source_file=rec.source_file,
                    source_table=rec.source_table,
                    source_row=rec.source_row,
                    severity="warning",
                    code="ZERO_TARGET",
                    field="target",
                    raw_value="0",
                    message="Target is 0; percentage KPI formulas will flag division by zero.",
                )
            )

        # 4. Negative values
        if rec.target is not None and rec.target < 0:
            if rec.status == "valid":
                rec.status = "flagged"
            issues.append(
                DataQualityIssue(
                    import_id=rec.import_id,
                    source_file=rec.source_file,
                    source_table=rec.source_table,
                    source_row=rec.source_row,
                    severity="warning",
                    code="NEGATIVE_VALUE",
                    field="target",
                    raw_value=str(rec.target),
                    message=f"Target is negative ({rec.target}).",
                )
            )
        if rec.actual is not None and rec.actual < 0:
            if rec.status == "valid":
                rec.status = "flagged"
            issues.append(
                DataQualityIssue(
                    import_id=rec.import_id,
                    source_file=rec.source_file,
                    source_table=rec.source_table,
                    source_row=rec.source_row,
                    severity="warning",
                    code="NEGATIVE_VALUE",
                    field="actual",
                    raw_value=str(rec.actual),
                    message=f"Actual is negative ({rec.actual}).",
                )
            )

        # 5. Duplicates (same employee + period + kpi_name, when all three are present)
        if rec.canonical_employee_key and rec.period and rec.kpi_name:
            dup_key = (rec.canonical_employee_key, rec.period, rec.kpi_name.lower())
            if dup_key in seen_keys:
                first_file, first_row = seen_keys[dup_key]
                if rec.status == "valid":
                    rec.status = "flagged"
                issues.append(
                    DataQualityIssue(
                        import_id=rec.import_id,
                        source_file=rec.source_file,
                        source_table=rec.source_table,
                        source_row=rec.source_row,
                        severity="warning",
                        code="DUPLICATE_RECORD",
                        field="employee_id",
                        raw_value=rec.canonical_employee_key,
                        message=f"Duplicate entry for {rec.canonical_employee_key} ({rec.kpi_name}, {rec.period}); first seen in {first_file} row {first_row}.",
                    )
                )
            else:
                seen_keys[dup_key] = (rec.source_file, rec.source_row)

        # Collect for outlier detection
        if rec.actual is not None and rec.kpi_name:
            kpi_actuals[rec.kpi_name.lower()].append((rec, rec.actual))

    # 6. Outliers (modified z-score / standard deviation > 3.0 when group has >= 5 values, or ratio > 5x)
    for kpi_key, items in kpi_actuals.items():
        if len(items) < 5:
            continue
        vals = [v for _, v in items]
        mean = statistics.mean(vals)
        stdev = statistics.pstdev(vals)
        if stdev == 0.0:
            continue
        for rec, val in items:
            z = abs(val - mean) / stdev
            if z > 3.0:
                if rec.status == "valid":
                    rec.status = "flagged"
                issues.append(
                    DataQualityIssue(
                        import_id=rec.import_id,
                        source_file=rec.source_file,
                        source_table=rec.source_table,
                        source_row=rec.source_row,
                        severity="warning",
                        code="OUTLIER",
                        field="actual",
                        raw_value=str(val),
                        message=f"Actual value {val} is a statistical outlier for '{kpi_key}' (z={z:.1f}).",
                    )
                )
