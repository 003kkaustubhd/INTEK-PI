"""M5 Dashboards tests: golden aggregation, filters, drill-down, CSV/HTML offline export, and 50k-row performance."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from app.analytics.dashboard import (
    DashboardFilters,
    DashboardRecord,
    build_dashboard_data,
    build_employee_drilldown,
    dashboard_to_csv_bytes,
)
from app.importers.service import parse_file
from app.processors.mapping import detect_table_mapping
from app.processors.pipeline import ApprovedProfile, TableInput, run_pipeline
from app.reporting.html_dashboard import generate_standalone_html_dashboard
from tests.conftest import AUTH

SAMPLES = Path(__file__).resolve().parents[2] / "resources" / "sample_data"


def _golden_dashboard_records() -> list[DashboardRecord]:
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
    out: list[DashboardRecord] = []
    for r in res.records:
        ach = r.kpi_values.get("achievement_pct", {})
        var = r.kpi_values.get("variance", {})
        out.append(
            DashboardRecord(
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
                achievement_pct=float(ach["value"]) if ach.get("status") == "ok" else None,
                variance=float(var["value"]) if var.get("status") == "ok" else None,
            )
        )
    return out


def test_dashboard_aggregation_matches_golden_data() -> None:
    recs = _golden_dashboard_records()
    data = build_dashboard_data(recs)

    k = data["kpis"]
    assert k["total_records"] == len(recs)
    assert k["distinct_employees"] >= 4
    assert k["distinct_departments"] >= 2
    assert k["avg_achievement_pct"] is not None
    assert k["median_achievement_pct"] is not None
    assert k["target_hit_rate_pct"] is not None

    # All chart payloads populated
    assert len(data["target_vs_actual"]["labels"]) >= 2
    assert len(data["department_comparison"]) >= 2
    assert len(data["monthly_trends"]["months"]) >= 3
    assert len(data["quarterly_comparison"]["quarters"]) >= 2
    assert len(data["employee_rankings"]["items"]) >= 4
    assert len(data["heatmap"]["x_labels"]) >= 2
    assert len(data["heatmap"]["y_labels"]) >= 2
    assert sum(data["performance_distribution"]["counts"]) == data["performance_distribution"]["total_scored"]

    # Department filter narrows scope while keeping full filter_options available
    first_dept = data["filter_options"]["departments"][0]
    filtered = build_dashboard_data(recs, DashboardFilters(department=first_dept))
    assert filtered["kpis"]["total_records"] < k["total_records"]
    assert len(filtered["department_comparison"]) == 1
    assert filtered["department_comparison"][0]["department"] == first_dept
    assert filtered["filter_options"]["departments"] == data["filter_options"]["departments"]

    # Quarter filter works (e.g., 2026-Q1)
    first_q = data["quarterly_comparison"]["quarters"][0]
    q_filtered = build_dashboard_data(recs, DashboardFilters(period=first_q))
    assert q_filtered["kpis"]["total_records"] > 0
    assert q_filtered["quarterly_comparison"]["quarters"] == [first_q]

    # Employee drill-down returns trend, KPIs, and lineage
    emp_key = data["employee_rankings"]["items"][0]["key"]
    dd = build_employee_drilldown(recs, emp_key)
    assert dd is not None
    assert dd["employee_key"] == emp_key
    assert dd["summary"]["records"] > 0
    assert len(dd["by_kpi"]) > 0
    assert all("source_file" in r and "source_row" in r for r in dd["records"])


def test_standalone_html_dashboard_is_fully_offline(tmp_path: Path) -> None:
    recs = _golden_dashboard_records()
    payload = build_dashboard_data(recs)
    out = tmp_path / "standalone_dashboard.html"
    generate_standalone_html_dashboard(payload, out, title="Offline Board Pack", initial_theme="dark")

    html_text = out.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in html_text
    assert "Offline Board Pack" in html_text
    assert "Plotly.react" in html_text
    assert "let isDark = true;" in html_text
    # Embedded Plotly bundle is vendored in resources/templates/, substantial (> 1 MB),
    # and contains zero external <script src=...> or <link href=http...> references.
    vendored = Path(__file__).resolve().parents[2] / "resources" / "templates" / "plotly-cartesian.min.js"
    assert vendored.is_file()
    assert out.stat().st_size > 1_000_000
    assert not re.search(r'<script[^>]+src\s*=\s*["\']https?://', html_text, re.IGNORECASE)
    assert not re.search(r'<link[^>]+href\s*=\s*["\']https?://', html_text, re.IGNORECASE)


def _find_headless_browser() -> str | None:
    for candidate in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ):
        if Path(candidate).is_file():
            return candidate
    for name in ("msedge", "chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def test_standalone_html_renders_all_charts_offline_in_real_browser(tmp_path: Path) -> None:
    """Open the standalone HTML dashboard in a real headless browser with all network
    traffic blackholed (--proxy-server=http://127.0.0.1:9) and verify Plotly renders all 7 SVG charts.
    """
    browser = _find_headless_browser()
    if not browser:
        pytest.skip("No Chromium/Edge browser installed for headless offline DOM check")

    recs = _golden_dashboard_records()
    payload = build_dashboard_data(recs)
    out = tmp_path / "offline_browser_check.html"
    generate_standalone_html_dashboard(payload, out, title="Offline Browser Proof", initial_theme="dark")

    proc = subprocess.run(
        [
            browser,
            "--headless",
            "--disable-gpu",
            "--no-sandbox",
            "--proxy-server=http://127.0.0.1:9",
            "--virtual-time-budget=3000",
            "--dump-dom",
            out.as_uri(),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        timeout=60,
    )
    assert proc.returncode == 0, f"Headless browser failed: {proc.stderr[:500]}"
    dom = proc.stdout
    assert "Offline Browser Proof" in dom
    assert "Avg Achievement" in dom
    assert "Target Hit Rate" in dom
    # All 7 Plotly charts must render real SVG elements with zero network access
    assert dom.count('class="main-svg"') >= 7, f"Expected >=7 rendered Plotly SVGs, got {dom.count('class=\"main-svg\"')}"


def test_dashboard_aggregation_50k_rows_performance() -> None:
    depts = ("Sales", "Support", "Quality", "Operations")
    kpis = ("Revenue", "CSAT", "Resolution Rate", "NPS")
    recs = [
        DashboardRecord(
            source_file="bulk_50k.csv",
            source_table="bulk",
            source_row=i + 2,
            employee_id=f"E{1000 + (i % 500)}",
            employee_name=f"Employee {i % 500}",
            canonical_employee_key=f"E{1000 + (i % 500)}",
            department=depts[i % 4],
            period=f"2026-{(i % 12) + 1:02d}",
            kpi_name=kpis[i % 4],
            target=100.0,
            actual=float(75 + (i % 50)),
            unit=None,
            status="valid",
            achievement_pct=float(75 + (i % 50)),
            variance=float((i % 50) - 25),
        )
        for i in range(50_000)
    ]

    t0 = time.perf_counter()
    payload = build_dashboard_data(recs)
    elapsed = time.perf_counter() - t0
    serialized_bytes = len(json.dumps(payload).encode("utf-8"))

    assert elapsed < 3.0, f"50k-row dashboard aggregation took too long: {elapsed:.2f}s"
    assert serialized_bytes < 60_000, f"Pre-aggregated payload too large: {serialized_bytes} bytes"
    assert payload["kpis"]["total_records"] == 50_000
    assert payload["employee_rankings"]["total_employees"] == 500
    assert len(payload["employee_rankings"]["items"]) == 25  # capped for fast UI rendering
    assert len(payload["monthly_trends"]["months"]) == 12
    assert len(payload["quarterly_comparison"]["quarters"]) == 4

    csv_bytes = dashboard_to_csv_bytes(payload, utf8_bom=True)
    assert csv_bytes.startswith(b"\xef\xbb\xbf")


def test_dashboards_api_end_to_end(client) -> None:
    # Auth required
    assert client.get("/api/v1/dashboards/overview").status_code == 401
    assert client.get("/api/v1/dashboards/export-csv").status_code == 401
    assert client.post("/api/v1/dashboards/export-html", json={}).status_code == 401

    # Import + approve + process one sample file
    assert client.post("/api/v1/imports", json={"path": str(SAMPLES / "kpi_q1_emp_id.csv")}, headers=AUTH).status_code == 200
    client.post("/api/v1/processing/run", headers=AUTH)
    rev = client.get("/api/v1/processing/reviews", headers=AUTH).json()["reviews"][0]
    client.post(f"/api/v1/processing/reviews/{rev['id']}/approve", json={"mapping": rev["suggested_mapping"]}, headers=AUTH)

    # Overview returns all pre-aggregated chart payloads
    ov = client.get("/api/v1/dashboards/overview", headers=AUTH)
    assert ov.status_code == 200
    body = ov.json()
    assert body["kpis"]["total_records"] > 0
    assert len(body["employee_rankings"]["items"]) > 0

    # Employee drill-down works
    emp_key = body["employee_rankings"]["items"][0]["key"]
    dd = client.get(f"/api/v1/dashboards/employee/{emp_key}", headers=AUTH)
    assert dd.status_code == 200
    assert dd.json()["employee_key"] == emp_key

    # CSV export returns UTF-8 BOM CSV
    csv_res = client.get("/api/v1/dashboards/export-csv", headers=AUTH)
    assert csv_res.status_code == 200
    assert csv_res.content.startswith(b"\xef\xbb\xbf")
    assert b"Department" in csv_res.content

    # Standalone HTML export writes offline file and records report history
    html_res = client.post("/api/v1/dashboards/export-html", json={"title": "Q1 Offline Pack", "theme": "dark"}, headers=AUTH)
    assert html_res.status_code == 200
    hist = html_res.json()
    assert hist["format"] == "html"
    out_file = Path(hist["output_path"])
    assert out_file.is_file()
    assert "Q1 Offline Pack" in out_file.read_text(encoding="utf-8")
