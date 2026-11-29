"""M4 Reporting tests: Excel (openpyxl + calamine), CSV (BOM/no-BOM), PDF, 50k-row benchmark, and Reports API."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import openpyxl
import pdfplumber
import pytest
from python_calamine import CalamineWorkbook

from app.importers.service import parse_file
from app.processors.mapping import detect_table_mapping
from app.processors.pipeline import ApprovedProfile, TableInput, run_pipeline
from app.reporting.csv_export import generate_csv_bundle
from app.reporting.data import ALL_SHEETS, IssueInput, RecordInput, ReportConfig, build_report_dataset
from app.reporting.excel import (
    CLEANED_HEADERS,
    DEPT_HEADERS,
    EMP_HEADERS,
    KPI_HEADERS,
    MONTH_HEADERS,
    QUALITY_HEADERS,
    RAW_HEADERS,
    generate_excel_workbook,
)
from app.reporting.pdf_report import generate_pdf_report
from tests.conftest import AUTH

SAMPLES = Path(__file__).resolve().parents[2] / "resources" / "sample_data"


def _golden_dataset():
    files = ["kpi_q1_emp_id.csv", "kpi_q2_employee_code.csv", "kpi_q3_staff_no.csv", "kpi_report_multisheet.xlsx"]
    inputs: list[TableInput] = []
    profiles: dict[str, ApprovedProfile] = {}
    for idx, fname in enumerate(files, start=1):
        parsed = parse_file(SAMPLES / fname)
        for tbl in parsed.tables:
            inputs.append(TableInput(import_id=idx, source_file=fname, table=tbl))
            prop = detect_table_mapping(tbl)
            if prop.is_kpi_table:
                profiles[prop.layout_key] = ApprovedProfile(prop.layout_key, prop.header_row, dict(prop.mapping))
    res = run_pipeline(inputs, profiles)
    rec_inputs = [
        RecordInput(
            source_file=r.source_file, source_table=r.source_table, source_row=r.source_row,
            employee_id=r.employee_id, employee_name=r.employee_name,
            canonical_employee_key=r.canonical_employee_key, department=r.department,
            period=r.period, kpi_name=r.kpi_name, target=r.target, actual=r.actual,
            unit=r.unit, status=r.status, rejection_reason=r.rejection_reason,
            kpi_values=r.kpi_values,
        )
        for r in res.records
    ]
    iss_inputs = [
        IssueInput(
            severity=i.severity, code=i.code, source_file=i.source_file, source_table=i.source_table,
            source_row=i.source_row, field=i.field, raw_value=i.raw_value, message=i.message,
        )
        for i in res.issues
    ]
    return build_report_dataset(rec_inputs, iss_inputs)


def test_excel_workbook_matches_golden_data_and_formatting(tmp_path: Path) -> None:
    ds = _golden_dataset()
    out = tmp_path / "golden.xlsx"
    generate_excel_workbook(ds, out, ReportConfig(title="Golden KPI Report", branding_text="Synthetic Test"))

    # Re-open with openpyxl and verify sheets, headers, row counts, formatting flags, and totals
    wb = openpyxl.load_workbook(out)
    assert tuple(wb.sheetnames) == ALL_SHEETS

    ws_raw = wb["Raw_Data"]
    assert [c.value for c in ws_raw[1]] == RAW_HEADERS
    assert ws_raw.max_row == 1 + len(ds.raw_rows)
    assert ws_raw.freeze_panes == "A2"
    assert ws_raw.auto_filter.ref is not None

    ws_clean = wb["Cleaned_Data"]
    assert [c.value for c in ws_clean[1]] == CLEANED_HEADERS
    assert ws_clean.max_row == 1 + len(ds.cleaned_rows)
    assert sum(len(cf.rules) for cf in ws_clean.conditional_formatting) >= 3  # green / amber / red rules

    ws_emp = wb["Employee_Summary"]
    assert ws_emp["A1"].value == "Golden KPI Report — Employee Summary"
    assert [c.value for c in ws_emp[4]] == EMP_HEADERS
    assert ws_emp.freeze_panes == "A5"
    # Totals row at bottom uses real SUM / AVERAGE formulas
    total_row = 4 + len(ds.employee_summary) + 1
    assert ws_emp.cell(total_row, 1).value == "Total / Average"
    assert str(ws_emp.cell(total_row, 5).value).startswith("=SUM(")
    assert str(ws_emp.cell(total_row, 9).value).startswith("=AVERAGE(")

    ws_dept = wb["Department_Summary"]
    assert [c.value for c in ws_dept[4]] == DEPT_HEADERS
    assert ws_dept.max_row == 4 + len(ds.department_summary) + 1

    ws_kpi = wb["KPI_Analysis"]
    assert [c.value for c in ws_kpi[4]] == KPI_HEADERS

    ws_month = wb["Monthly_Trends"]
    assert [c.value for c in ws_month[4]] == MONTH_HEADERS

    ws_dq = wb["Data_Quality_Report"]
    assert [c.value for c in ws_dq[4]] == QUALITY_HEADERS
    assert ws_dq.max_row == 4 + len(ds.quality_rows)
    assert sum(len(cf.rules) for cf in ws_dq.conditional_formatting) >= 2
    wb.close()

    # Cross-check with independent Rust XLSX reader (python-calamine)
    cal = CalamineWorkbook.from_path(str(out))
    assert tuple(cal.sheet_names) == ALL_SHEETS


def test_csv_bundle_encoding_bom_and_no_bom(tmp_path: Path) -> None:
    ds = _golden_dataset()
    bom_dir = tmp_path / "csv_bom"
    written = generate_csv_bundle(ds, bom_dir, ReportConfig(utf8_bom=True))
    assert len(written) == 6
    cleaned_bytes = (bom_dir / "cleaned_data.csv").read_bytes()
    assert cleaned_bytes.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel
    assert "José Sampleton" in cleaned_bytes.decode("utf-8-sig")

    plain_dir = tmp_path / "csv_plain"
    generate_csv_bundle(ds, plain_dir, ReportConfig(utf8_bom=False))
    plain_bytes = (plain_dir / "cleaned_data.csv").read_bytes()
    assert not plain_bytes.startswith(b"\xef\xbb\xbf")


def test_pdf_summary_report_readable_and_contains_sections(tmp_path: Path) -> None:
    ds = _golden_dataset()
    out = tmp_path / "summary.pdf"
    generate_pdf_report(ds, out, ReportConfig(title="Q1 Executive KPI Summary", branding_text="ACME HR"))
    assert out.read_bytes().startswith(b"%PDF-")

    with pdfplumber.open(str(out)) as pdf:
        full_text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    assert "Q1 Executive KPI Summary" in full_text
    assert "Executive Summary" in full_text
    assert "Department Summary" in full_text
    assert "Data Quality Notes" in full_text


def _process_rss_bytes() -> int:
    """Return current process resident memory in bytes (Windows & Linux, stdlib only)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(counters)
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
        return int(counters.WorkingSetSize)
    import resource

    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * 1024


def test_large_50k_rows_excel_time_and_memory(tmp_path: Path) -> None:
    # Generate 50,000 synthetic KPI records and verify fast, low-memory write_only export.
    depts = ("Sales", "Support", "Quality", "Operations")
    recs = [
        RecordInput(
            source_file="bulk_50k.csv", source_table="bulk", source_row=i + 2,
            employee_id=f"E{1000 + (i % 500)}", employee_name=f"Employee {i % 500}",
            canonical_employee_key=f"E{1000 + (i % 500)}", department=depts[i % 4],
            period=f"2026-{(i % 12) + 1:02d}", kpi_name="Revenue",
            target=100.0, actual=float(80 + (i % 40)), unit=None, status="valid",
            rejection_reason=None,
            kpi_values={
                "achievement_pct": {"value": float(80 + (i % 40)), "status": "ok", "note": None},
                "variance": {"value": float((i % 40) - 20), "status": "ok", "note": None},
                "variance_pct": {"value": float((i % 40) - 20), "status": "ok", "note": None},
            },
        )
        for i in range(50_000)
    ]

    rss_before = _process_rss_bytes()
    t0 = time.perf_counter()
    ds = build_report_dataset(recs, [])
    out = tmp_path / "bulk_50k.xlsx"
    generate_excel_workbook(ds, out)
    elapsed = time.perf_counter() - t0
    rss_delta = max(0, _process_rss_bytes() - rss_before)

    assert elapsed < 30.0, f"50k-row workbook took too long: {elapsed:.2f}s"
    assert rss_delta < 400 * 1024 * 1024, f"50k-row memory delta too high: {rss_delta / 1_048_576:.1f} MB"

    # Verify with fast calamine reader that all 50,000 rows are intact.
    cal = CalamineWorkbook.from_path(str(out))
    assert tuple(cal.sheet_names) == ALL_SHEETS
    cleaned_rows = cal.get_sheet_by_name("Cleaned_Data").to_python()
    assert len(cleaned_rows) == 50_001  # header + 50,000 rows

    # Verify streaming-mode styling is preserved:
    # - Cleaned_Data (50k rows) has conditional-formatting zebra rule + achievement rules
    # - Department_Summary (4 rows) has full per-cell borders/zebra/totals styling
    with zipfile.ZipFile(out) as zf:
        cleaned_xml = zf.read("xl/worksheets/sheet2.xml").decode("utf-8", errors="ignore")
        dept_xml = zf.read("xl/worksheets/sheet4.xml").decode("utf-8", errors="ignore")
    assert "MOD(ROW(),2)=" in cleaned_xml
    assert "greaterThanOrEqual" in cleaned_xml
    assert "<f>SUM(" in dept_xml
    assert 's="' in dept_xml  # styled cells present in write_only summary sheet


def _find_soffice() -> str | None:
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    for candidate in (
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _has_ms_excel() -> bool:
    if sys.platform != "win32":
        return False
    return any(
        Path(p).is_file()
        for p in (
            r"C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\EXCEL.EXE",
            r"C:\Program Files\Microsoft Office\Office16\EXCEL.EXE",
        )
    )


def test_workbook_opens_cleanly_in_excel_or_libreoffice(tmp_path: Path) -> None:
    """Verify the generated workbook opens cleanly in real Excel or LibreOffice headless
    and that recalculated =SUM()/=AVERAGE() formulas match the engine's exact totals.
    """
    ds = _golden_dataset()
    out = tmp_path / "golden_office.xlsx"
    generate_excel_workbook(ds, out, ReportConfig(title="Office Verify Report", branding_text="Synthetic"))

    expected_emp_records = sum(r[4] for r in ds.employee_summary)
    expected_emp_target = sum(r[5] for r in ds.employee_summary)
    expected_emp_actual = sum(r[6] for r in ds.employee_summary)
    expected_dept_records = sum(r[2] for r in ds.department_summary)
    emp_total_row = 4 + len(ds.employee_summary) + 1
    dept_total_row = 4 + len(ds.department_summary) + 1

    soffice = _find_soffice()
    if soffice:
        conv_dir = tmp_path / "lo_out"
        conv_dir.mkdir()
        proc = subprocess.run(
            [soffice, "--headless", "--convert-to", "xlsx", "--outdir", str(conv_dir), str(out)],
            capture_output=True, text=True, timeout=60,
        )
        assert proc.returncode == 0, f"LibreOffice failed: {proc.stderr}"
        wb = openpyxl.load_workbook(conv_dir / out.name, data_only=True)
        assert tuple(wb.sheetnames) == ALL_SHEETS
        ws_emp = wb["Employee_Summary"]
        ws_dept = wb["Department_Summary"]
        assert abs(float(ws_emp.cell(emp_total_row, 5).value) - expected_emp_records) < 0.01
        assert abs(float(ws_emp.cell(emp_total_row, 6).value) - expected_emp_target) < 0.01
        assert abs(float(ws_emp.cell(emp_total_row, 7).value) - expected_emp_actual) < 0.01
        assert abs(float(ws_dept.cell(dept_total_row, 3).value) - expected_dept_records) < 0.01
        wb.close()
        return

    if _has_ms_excel():
        ps = (
            "$ErrorActionPreference = 'Stop'; "
            "$excel = New-Object -ComObject Excel.Application; "
            "$excel.Visible = $false; $excel.DisplayAlerts = $false; "
            "try { "
            f"  $wb = $excel.Workbooks.Open('{str(out)}', 0, $true); "
            "  $excel.CalculateFull(); "
            "  $sheets = @($wb.Worksheets | ForEach-Object { $_.Name }); "
            "  $emp = $wb.Worksheets.Item('Employee_Summary'); "
            "  $dept = $wb.Worksheets.Item('Department_Summary'); "
            "  $res = @{ "
            "    sheets = $sheets; "
            f"    emp_records = [double]$emp.Cells.Item({emp_total_row}, 5).Value2; "
            f"    emp_target = [double]$emp.Cells.Item({emp_total_row}, 6).Value2; "
            f"    emp_actual = [double]$emp.Cells.Item({emp_total_row}, 7).Value2; "
            f"    dept_records = [double]$dept.Cells.Item({dept_total_row}, 3).Value2; "
            "  }; "
            "  $res | ConvertTo-Json -Compress; "
            "  $wb.Close($false); "
            "} finally { "
            "  $excel.Quit(); "
            "  [System.Runtime.Interopservices.Marshal]::ReleaseComObject($excel) | Out-Null; "
            "}"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=60,
        )
        assert proc.returncode == 0, f"Excel COM open failed: {proc.stderr}\n{proc.stdout}"
        data = json.loads(proc.stdout.strip())
        assert tuple(data["sheets"]) == ALL_SHEETS
        assert abs(data["emp_records"] - expected_emp_records) < 0.01
        assert abs(data["emp_target"] - expected_emp_target) < 0.01
        assert abs(data["emp_actual"] - expected_emp_actual) < 0.01
        assert abs(data["dept_records"] - expected_dept_records) < 0.01
        return

    pytest.skip("Neither LibreOffice nor Microsoft Excel is installed on this machine")


def test_reports_api_templates_generate_history_and_delete(client) -> None:
    # Auth required
    assert client.get("/api/v1/reports/templates").status_code == 401
    assert client.get("/api/v1/reports/history").status_code == 401
    assert client.post("/api/v1/reports/generate", json={"format": "xlsx"}).status_code == 401

    # Generating before processing returns 409
    assert client.post("/api/v1/reports/generate", json={"format": "xlsx"}, headers=AUTH).status_code == 409

    # Import + approve + process one sample file
    imp = client.post("/api/v1/imports", json={"path": str(SAMPLES / "kpi_q1_emp_id.csv")}, headers=AUTH)
    assert imp.status_code == 200
    client.post("/api/v1/processing/run", headers=AUTH)
    rev = client.get("/api/v1/processing/reviews", headers=AUTH).json()["reviews"][0]
    client.post(f"/api/v1/processing/reviews/{rev['id']}/approve", json={"mapping": rev["suggested_mapping"]}, headers=AUTH)

    # Default template exists; create a custom template too
    tpls = client.get("/api/v1/reports/templates", headers=AUTH).json()
    assert len(tpls) == 1 and tpls[0]["is_default"] is True
    custom = client.post(
        "/api/v1/reports/templates",
        json={"name": "Exec Brief", "title": "Executive KPI Brief", "sheets": ["Employee_Summary", "Department_Summary"]},
        headers=AUTH,
    )
    assert custom.status_code == 200
    custom_id = custom.json()["id"]

    # Generate XLSX, CSV, PDF
    g_xlsx = client.post("/api/v1/reports/generate", json={"format": "xlsx", "template_id": custom_id}, headers=AUTH)
    g_csv = client.post("/api/v1/reports/generate", json={"format": "csv", "utf8_bom": True}, headers=AUTH)
    g_pdf = client.post("/api/v1/reports/generate", json={"format": "pdf"}, headers=AUTH)
    assert g_xlsx.status_code == 200 and g_csv.status_code == 200 and g_pdf.status_code == 200

    xlsx_path = Path(g_xlsx.json()["output_path"])
    assert xlsx_path.is_file()
    wb = openpyxl.load_workbook(xlsx_path)
    assert wb.sheetnames == ["Employee_Summary", "Department_Summary"]
    wb.close()

    # History + Overview counter updated
    hist = client.get("/api/v1/reports/history", headers=AUTH).json()
    assert len(hist) == 3
    assert client.get("/api/v1/overview", headers=AUTH).json()["counters"]["reports_generated"] == 3

    # Delete removes both history record and generated file
    del_id = g_xlsx.json()["id"]
    assert client.delete(f"/api/v1/reports/history/{del_id}", headers=AUTH).status_code == 204
    assert not xlsx_path.exists()
    assert len(client.get("/api/v1/reports/history", headers=AUTH).json()) == 2
