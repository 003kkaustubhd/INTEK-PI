"""CSV bundle export: cleaned data and each summary, with UTF-8 BOM option for Excel."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from app.reporting.data import ReportConfig, ReportDataset
from app.reporting.excel import (
    CLEANED_HEADERS,
    DEPT_HEADERS,
    EMP_HEADERS,
    KPI_HEADERS,
    MONTH_HEADERS,
    QUALITY_HEADERS,
)


def _write_csv(path: Path, headers: list[str], rows: list[list[Any]], *, encoding: str) -> None:
    with path.open("w", encoding=encoding, newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for r in rows:
            writer.writerow(["" if v is None else v for v in r])


def generate_csv_bundle(
    dataset: ReportDataset,
    output_dir: Path,
    config: ReportConfig | None = None,
) -> list[Path]:
    """Export cleaned data and all summary tables into output_dir."""
    cfg = config or ReportConfig()
    output_dir.mkdir(parents=True, exist_ok=True)
    enc = "utf-8-sig" if cfg.utf8_bom else "utf-8"

    exports: list[tuple[str, list[str], list[list[Any]]]] = [
        ("cleaned_data.csv", CLEANED_HEADERS, dataset.cleaned_rows),
        ("employee_summary.csv", EMP_HEADERS, dataset.employee_summary),
        ("department_summary.csv", DEPT_HEADERS, dataset.department_summary),
        ("kpi_analysis.csv", KPI_HEADERS, dataset.kpi_analysis),
        ("monthly_trends.csv", MONTH_HEADERS, dataset.monthly_trends),
        ("data_quality_report.csv", QUALITY_HEADERS, dataset.quality_rows),
    ]
    written: list[Path] = []
    for filename, headers, rows in exports:
        dest = output_dir / filename
        _write_csv(dest, headers, rows, encoding=enc)
        written.append(dest)
    return written
