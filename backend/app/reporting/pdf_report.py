"""PDF executive summary report (ReportLab): KPI overview, department/KPI/employee tables, and data quality notes."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.reporting.data import ReportConfig, ReportDataset


def _fmt(val: Any) -> str:
    if val is None:
        return "—"
    if isinstance(val, float):
        return f"{val:,.2f}"
    return str(val)


def _styled_table(headers: list[str], rows: list[list[Any]], col_widths: list[float] | None = None) -> Table:
    data = [headers] + [[_fmt(v) for v in r] for r in rows]
    tbl = Table(data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 8.5),
            ("FONTSIZE", (0, 1), (-1, -1), 8),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ])
    )
    return tbl


def generate_pdf_report(
    dataset: ReportDataset,
    output_path: Path,
    config: ReportConfig | None = None,
) -> Path:
    """Generate an executive summary PDF report."""
    cfg = config or ReportConfig()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("KpiTitle", parent=styles["Title"], textColor=colors.HexColor("#0F172A"), spaceAfter=4)
    sub_style = ParagraphStyle("KpiSub", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#475569"), spaceAfter=12)
    h2_style = ParagraphStyle("KpiH2", parent=styles["Heading2"], fontSize=11, textColor=colors.HexColor("#1E293B"), spaceBefore=10, spaceAfter=4)

    story: list[Any] = [
        Paragraph(cfg.title, title_style),
        Paragraph(f"{cfg.branding_text} · Generated {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}", sub_style),
    ]

    # Executive Summary
    story.append(Paragraph("Executive Summary", h2_style))
    story.append(_styled_table(["Metric", "Value"], dataset.dashboard_kpis, col_widths=[80 * mm, 50 * mm]))
    story.append(Spacer(1, 6))

    # Department Summary
    if dataset.department_summary:
        story.append(Paragraph("Department Summary", h2_style))
        dept_rows = [[r[0], r[1], r[2], r[3], r[4], f"{r[6]:.1f}%" if r[6] is not None else "—", r[7]] for r in dataset.department_summary]
        story.append(_styled_table(["Department", "Employees", "Records", "Target", "Actual", "Avg Ach %", "Flagged"], dept_rows))
        story.append(Spacer(1, 6))

    # KPI Analysis
    if dataset.kpi_analysis:
        story.append(Paragraph("KPI Analysis", h2_style))
        kpi_rows = [[r[0], r[1], r[2], r[3], f"{r[4]:.1f}%" if r[4] is not None else "—", r[7]] for r in dataset.kpi_analysis]
        story.append(_styled_table(["KPI", "Records", "Target", "Actual", "Avg Ach %", "Flagged"], kpi_rows))
        story.append(Spacer(1, 6))

    # Top Employee Summary (up to 15 rows for concise PDF)
    if dataset.employee_summary:
        story.append(Paragraph("Employee Summary (Top 15)", h2_style))
        emp_rows = [
            [r[1] or r[0], r[2], r[3], r[4], f"{r[8]:.1f}%" if r[8] is not None else "—", r[9]]
            for r in dataset.employee_summary[:15]
        ]
        story.append(_styled_table(["ID", "Employee", "Department", "Records", "Avg Ach %", "Flagged"], emp_rows))
        story.append(Spacer(1, 6))

    # Data Quality Notes
    story.append(Paragraph("Data Quality Notes", h2_style))
    if not dataset.quality_rows:
        story.append(Paragraph("No data-quality issues were recorded.", styles["Normal"]))
    else:
        by_code: dict[str, int] = {}
        for r in dataset.quality_rows:
            by_code[str(r[1])] = by_code.get(str(r[1]), 0) + 1
        summary_rows = [[code, count] for code, count in sorted(by_code.items(), key=lambda x: -x[1])]
        story.append(_styled_table(["Issue Code", "Count"], summary_rows, col_widths=[80 * mm, 30 * mm]))

    doc = SimpleDocTemplate(str(output_path), pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm, bottomMargin=16 * mm)
    doc.build(story)
    return output_path
