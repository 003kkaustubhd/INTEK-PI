"""Golden-file and edge-case tests for the M3 KPI Engine and Processing/Analytics APIs."""

from __future__ import annotations

from pathlib import Path

from app.importers.base import ParsedTable
from app.importers.common import ParseContext
from app.importers.detect import Detection
from app.importers.limits import Limits
from app.importers.ocr import find_tesseract
from app.importers.service import parse_file
from app.processors.mapping import detect_table_mapping
from app.processors.pipeline import ApprovedProfile, TableInput, run_pipeline
from tests.conftest import AUTH

SAMPLES = Path(__file__).resolve().parents[2] / "resources" / "sample_data"
HAVE_OCR = find_tesseract(ParseContext(Limits(), Detection("x", ""))) is not None

SAMPLE_FILES = [
    "kpi_q1_emp_id.csv",
    "kpi_q2_employee_code.csv",
    "kpi_q3_staff_no.csv",
    "kpi_report_multisheet.xlsx",
    "kpi_legacy_2012.xls",
    "performance_review.docx",
    "kpi_table_text.pdf",
    "hr_export.sqlite",
    "hr_export.sql",
    "team_targets.json",
    "nested_kpi.json",
    "meeting_notes.txt",
    "targets_pipe.txt",
]


def _load_sample_tables() -> list[TableInput]:
    files = list(SAMPLE_FILES)
    if HAVE_OCR:
        files.extend(["kpi_scanned.pdf", "scanned_note.png"])
    inputs: list[TableInput] = []
    for idx, fname in enumerate(files, start=1):
        res = parse_file(SAMPLES / fname)
        for tbl in res.tables:
            inputs.append(TableInput(import_id=idx, source_file=fname, table=tbl))
    return inputs


def test_new_layouts_require_review_by_default_never_guessed() -> None:
    inputs = _load_sample_tables()
    res = run_pipeline(inputs, approved_profiles={}, auto_accept_mappings=False)
    # With no approved profiles and auto-accept OFF (default), no KPI rows are guessed.
    assert res.records == []
    pending = [r for r in res.reviews if r.status == "needs_review"]
    skipped = [r for r in res.reviews if r.status == "skipped_non_kpi"]
    assert len(pending) >= 12
    # Non-KPI tables like Notes, Lookup, employees are classified as skipped_non_kpi, never lost silently.
    skipped_names = {(r.source_file, r.source_table) for r in skipped}
    assert ("kpi_report_multisheet.xlsx", "Notes") in skipped_names
    assert ("kpi_report_multisheet.xlsx", "Lookup") in skipped_names
    assert ("hr_export.sqlite", "employees") in skipped_names


def test_golden_consolidation_of_all_sample_files_with_lineage() -> None:
    inputs = _load_sample_tables()
    # Approve all proposed KPI layouts (simulating one-time user approval).
    profiles: dict[str, ApprovedProfile] = {}
    for item in inputs:
        prop = detect_table_mapping(item.table)
        if prop.is_kpi_table:
            profiles[prop.layout_key] = ApprovedProfile(
                layout_key=prop.layout_key,
                header_row=prop.header_row,
                mapping=dict(prop.mapping),
            )

    res = run_pipeline(inputs, approved_profiles=profiles, auto_accept_mappings=False)

    # Every approved KPI table was consolidated with full lineage.
    assert len(res.records) >= 95
    assert all(r.source_file and r.source_table and r.source_row >= 2 for r in res.records)
    sources_present = {r.source_file for r in res.records}
    for expected_file in (
        "kpi_q1_emp_id.csv",
        "kpi_q2_employee_code.csv",
        "kpi_q3_staff_no.csv",
        "kpi_report_multisheet.xlsx",
        "kpi_legacy_2012.xls",
        "performance_review.docx",
        "kpi_table_text.pdf",
        "hr_export.sqlite",
        "hr_export.sql",
        "team_targets.json",
        "nested_kpi.json",
        "targets_pipe.txt",
    ):
        assert expected_file in sources_present, f"Missing consolidated records from {expected_file}"

    # Verify specific cleaned values from golden sample files:
    # 1. kpi_q2_employee_code.csv: thousand separators, mixed dates, European decimal comma, N/A
    q2 = [r for r in res.records if r.source_file == "kpi_q2_employee_code.csv"]
    assert len(q2) == 10
    e1001_q2 = next(r for r in q2 if r.employee_id == "E1001")
    assert e1001_q2.period == "2026-04-15"
    assert e1001_q2.target == 1250.5 and e1001_q2.actual == 1300.0
    e1005_q2 = next(r for r in q2 if r.employee_id == "E1005")
    assert e1005_q2.period == "2026-04-15" and e1005_q2.actual == 93.5
    e1006_q2 = next(r for r in q2 if r.employee_id == "E1006")
    assert e1006_q2.actual is None  # "N/A" cleaned to None

    # 2. kpi_q3_staff_no.csv: "e1003 " normalized to "E1003", "95%" -> 95.0 with unit "%"
    q3 = [r for r in res.records if r.source_file == "kpi_q3_staff_no.csv"]
    assert len(q3) == 9
    e1001_q3 = next(r for r in q3 if r.employee_id == "E1001")
    assert e1001_q3.actual == 95.0 and e1001_q3.unit == "%"
    assert e1001_q3.kpi_values["achievement_pct"]["value"] == 95.0
    e1003_q3 = [r for r in q3 if r.employee_id == "E1003"]
    assert len(e1003_q3) == 2  # both rows kept, duplicate flagged

    # 3. kpi_report_multisheet.xlsx: "1 05" flagged as INVALID_NUMBER, never silently dropped
    q1_xlsx = [r for r in res.records if r.source_file == "kpi_report_multisheet.xlsx" and r.source_table == "Q1 Data"]
    assert len(q1_xlsx) == 12
    e1007 = next(r for r in q1_xlsx if r.employee_id == "E1007")
    assert e1007.status == "flagged" and e1007.actual is None

    # 4. hr_export.sqlite: `employees` reference table backfills employee_name & department onto `kpi_results`
    sql_recs = [r for r in res.records if r.source_file == "hr_export.sqlite" and r.source_table == "kpi_results"]
    assert len(sql_recs) == 12
    assert any(r.employee_id == "E1001" and r.employee_name == "Asha Testperson" for r in sql_recs)

    # 5. Cleaning log and data-quality issues are populated
    assert len(res.cleaning_changes) > 20
    issue_codes = {i.code for i in res.issues}
    assert {"MISSING_ACTUAL", "DUPLICATE_RECORD", "INVALID_NUMBER", "MISSING_PERIOD"}.issubset(issue_codes)


def test_edge_cases_zero_target_ambiguous_employee_negative_rejected_outlier() -> None:
    tbl = ParsedTable(
        name="EdgeCases",
        rows=[
            ["Emp ID", "Employee Name", "Department", "Period", "KPI Name", "Target", "Actual"],
            ["E001", "Alex Smith", "Sales", "2026-01", "Revenue", "100", "90"],
            ["E002", "Alex Smith", "Support", "2026-01", "Revenue", "100", "95"],
            # Ambiguous: no ID, name matches BOTH E001 and E002 -> must NEVER auto-merge
            [None, "Alex Smith", "Sales", "2026-02", "Revenue", "100", "85"],
            # Zero target -> ZERO_TARGET + div_by_zero formula status
            ["E001", "Alex Smith", "Sales", "2026-02", "Revenue", "0", "50"],
            # Negative value + inconsistent department for E001 (Support vs Sales)
            ["E001", "Alex Smith", "Support", "2026-03", "Revenue", "100", "-10"],
            # Missing all identifiers -> rejected, kept with reason
            [None, None, None, "2026-03", "Revenue", "100", "80"],
            # Extra normal rows + 1 huge outlier
            ["E003", "Pat One", "Sales", "2026-01", "Revenue", "100", "100"],
            ["E004", "Pat Two", "Sales", "2026-01", "Revenue", "100", "102"],
            ["E005", "Pat Three", "Sales", "2026-01", "Revenue", "100", "98"],
            ["E006", "Pat Four", "Sales", "2026-01", "Revenue", "100", "101"],
            ["E007", "Pat Five", "Sales", "2026-01", "Revenue", "100", "99"],
            ["E008", "Pat Six", "Sales", "2026-01", "Revenue", "100", "97"],
            ["E009", "Pat Seven", "Sales", "2026-01", "Revenue", "100", "103"],
            ["E010", "Pat Eight", "Sales", "2026-01", "Revenue", "100", "50000"],
        ],
        row_count=15,
        column_count=7,
        has_named_columns=True,
    )
    prop = detect_table_mapping(tbl)
    profiles = {prop.layout_key: ApprovedProfile(prop.layout_key, prop.header_row, dict(prop.mapping))}
    res = run_pipeline([TableInput(1, "edge.csv", tbl)], profiles)

    # All 14 data rows are preserved (none silently dropped).
    assert len(res.records) == 14
    codes = {i.code for i in res.issues}
    assert {
        "AMBIGUOUS_EMPLOYEE",
        "ZERO_TARGET",
        "NEGATIVE_VALUE",
        "INCONSISTENT_DEPARTMENT",
        "MISSING_IDENTIFIER",
        "OUTLIER",
    }.issubset(codes)

    ambiguous = res.records[2]
    assert ambiguous.canonical_employee_key is None
    assert ambiguous.status == "flagged"

    zero_rec = res.records[3]
    assert zero_rec.kpi_values["achievement_pct"]["status"] == "div_by_zero"
    assert zero_rec.kpi_values["variance"]["value"] == 50.0

    rejected = res.records[5]
    assert rejected.status == "rejected" and rejected.rejection_reason is not None


def test_processing_and_analytics_api_end_to_end(client) -> None:
    # Auth required on all new endpoints
    for method, path in (
        ("post", "/api/v1/processing/run"),
        ("get", "/api/v1/processing/reviews"),
        ("get", "/api/v1/processing/cleaning-log"),
        ("get", "/api/v1/processing/issues"),
        ("get", "/api/v1/analytics/records"),
        ("get", "/api/v1/analytics/summary"),
        ("get", "/api/v1/analytics/formulas"),
    ):
        assert getattr(client, method)(path).status_code == 401

    # Import two sample CSVs
    r1 = client.post("/api/v1/imports", json={"path": str(SAMPLES / "kpi_q1_emp_id.csv")}, headers=AUTH)
    r2 = client.post("/api/v1/imports", json={"path": str(SAMPLES / "kpi_q2_employee_code.csv")}, headers=AUTH)
    assert r1.status_code == 200 and r2.status_code == 200

    # First run: both layouts need one-time review (auto-accept is OFF by default)
    run1 = client.post("/api/v1/processing/run", headers=AUTH).json()
    assert run1["reviews_pending"] == 2 and run1["records_total"] == 0

    revs = client.get("/api/v1/processing/reviews", headers=AUTH).json()["reviews"]
    assert len(revs) == 2

    # Approve both layouts -> profiles saved and files consolidated automatically
    for rev in revs:
        appr = client.post(
            f"/api/v1/processing/reviews/{rev['id']}/approve",
            json={"mapping": rev["suggested_mapping"]},
            headers=AUTH,
        )
        assert appr.status_code == 200

    # Re-running processing applies the saved profiles automatically with 0 pending reviews!
    run2 = client.post("/api/v1/processing/run", headers=AUTH).json()
    assert run2["reviews_pending"] == 0
    assert run2["documents_processed"] == 2
    assert run2["records_total"] == 22  # 12 from q1 + 10 from q2

    # Overview documents_processed counter updated
    ov = client.get("/api/v1/overview", headers=AUTH).json()
    assert ov["counters"]["documents_processed"] == 2

    # Cleaning log, issues, records, summary
    assert len(client.get("/api/v1/processing/cleaning-log", headers=AUTH).json()) > 0
    assert len(client.get("/api/v1/processing/issues", headers=AUTH).json()) > 0
    recs = client.get("/api/v1/analytics/records", headers=AUTH).json()
    assert len(recs) == 22
    summary = client.get("/api/v1/analytics/summary", headers=AUTH).json()
    assert summary["total_records"] == 22 and summary["distinct_employees"] == 10

    # Custom formula: safe one succeeds, unsafe one rejected with 400
    bad_f = client.post(
        "/api/v1/analytics/formulas",
        json={"key": "evil", "label": "Evil", "expression": "__import__('os').system('ls')"},
        headers=AUTH,
    )
    assert bad_f.status_code == 400

    good_f = client.post(
        "/api/v1/analytics/formulas",
        json={"key": "gap_abs", "label": "Absolute Gap", "expression": "abs(Actual - Target)"},
        headers=AUTH,
    )
    assert good_f.status_code == 200
    recs_after = client.get("/api/v1/analytics/records", headers=AUTH).json()
    assert any("gap_abs" in r["kpi_values"] for r in recs_after)

    assert client.delete("/api/v1/analytics/formulas/gap_abs", headers=AUTH).status_code == 204
    assert client.delete("/api/v1/analytics/formulas/achievement_pct", headers=AUTH).status_code == 400
