"""Employee and department identification: match by ID first, then name. Never auto-merge ambiguous matches."""

from __future__ import annotations

import unicodedata
from collections import defaultdict

from app.processors.schema import CanonicalRecord, DataQualityIssue


def _norm_name(name: str) -> str:
    """Lowercase, strip accents/diacritics, and collapse whitespace for identity matching."""
    nfkd = unicodedata.normalize("NFKD", name)
    ascii_ish = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return " ".join(ascii_ish.lower().split())


def resolve_identities(
    records: list[CanonicalRecord],
    issues: list[DataQualityIssue],
    reference_employees: list[tuple[str, str | None, str | None]] | None = None,
) -> None:
    """Resolve canonical_employee_key across records and flag ambiguous names or inconsistent departments.

    `reference_employees` is an optional list of (employee_id, employee_name, department) tuples
    extracted from non-KPI employee directory tables (such as hr_export.sqlite's `employees` table).
    """
    # Step 1: Build ID -> known names and ID -> known departments from reference tables + records with IDs.
    id_to_names: dict[str, set[str]] = defaultdict(set)
    id_to_depts: dict[str, set[str]] = defaultdict(set)
    name_to_ids: dict[str, set[str]] = defaultdict(set)

    for eid, ename, dept in reference_employees or []:
        if not eid:
            continue
        if ename:
            id_to_names[eid].add(ename)
            name_to_ids[_norm_name(ename)].add(eid)
        if dept:
            id_to_depts[eid].add(dept)

    for rec in records:
        if rec.employee_id:
            if rec.employee_name:
                id_to_names[rec.employee_id].add(rec.employee_name)
                name_to_ids[_norm_name(rec.employee_name)].add(rec.employee_id)
            if rec.department:
                id_to_depts[rec.employee_id].add(rec.department)

    # Step 2: Assign canonical_employee_key to each record.
    for rec in records:
        if rec.employee_id:
            rec.canonical_employee_key = rec.employee_id
            # Backfill name if missing: unambiguous if 1 name, or if all shorter names are prefixes of the longest.
            if not rec.employee_name:
                names = id_to_names.get(rec.employee_id, set())
                if len(names) == 1:
                    rec.employee_name = next(iter(names))
                elif names:
                    longest = max(names, key=len)
                    norm_long = _norm_name(longest)
                    if all(norm_long.startswith(_norm_name(n)) for n in names):
                        rec.employee_name = longest
            if not rec.department and len(id_to_depts.get(rec.employee_id, ())) == 1:
                rec.department = next(iter(id_to_depts[rec.employee_id]))
            continue

        if rec.employee_name:
            norm = _norm_name(rec.employee_name)
            matched_ids = name_to_ids.get(norm, set())
            if len(matched_ids) == 1:
                rec.canonical_employee_key = next(iter(matched_ids))
            elif len(matched_ids) > 1:
                # Ambiguous match: NEVER auto-merge; flag for human review.
                rec.canonical_employee_key = None
                if rec.status == "valid":
                    rec.status = "flagged"
                issues.append(
                    DataQualityIssue(
                        import_id=rec.import_id,
                        source_file=rec.source_file,
                        source_table=rec.source_table,
                        source_row=rec.source_row,
                        severity="warning",
                        code="AMBIGUOUS_EMPLOYEE",
                        field="employee_name",
                        raw_value=rec.employee_name,
                        message=f"Name '{rec.employee_name}' matches multiple employee IDs ({', '.join(sorted(matched_ids))}); not auto-merged.",
                    )
                )
            else:
                # Unmatched by ID: keep name as provisional key and note missing ID.
                rec.canonical_employee_key = f"NAME:{norm}"
                issues.append(
                    DataQualityIssue(
                        import_id=rec.import_id,
                        source_file=rec.source_file,
                        source_table=rec.source_table,
                        source_row=rec.source_row,
                        severity="info",
                        code="MISSING_EMPLOYEE_ID",
                        field="employee_id",
                        raw_value=None,
                        message=f"No employee ID for '{rec.employee_name}'; matched by name only.",
                    )
                )

    # Step 3: Flag inconsistent departments per employee_id across the consolidated dataset.
    for eid, depts in sorted(id_to_depts.items()):
        if len(depts) > 1:
            dept_list = ", ".join(sorted(depts))
            for rec in records:
                if rec.canonical_employee_key == eid:
                    if rec.status == "valid":
                        rec.status = "flagged"
                    issues.append(
                        DataQualityIssue(
                            import_id=rec.import_id,
                            source_file=rec.source_file,
                            source_table=rec.source_table,
                            source_row=rec.source_row,
                            severity="warning",
                            code="INCONSISTENT_DEPARTMENT",
                            field="department",
                            raw_value=rec.department,
                            message=f"Employee {eid} appears in multiple departments ({dept_list}).",
                        )
                    )
