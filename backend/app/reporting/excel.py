"""Excel workbook generator (openpyxl) with 8 sheets, styling, filters, frozen headers,
conditional formatting, totals formulas, and a fast write_only path for 50k+ row datasets.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.reporting.data import ALL_SHEETS, ReportConfig, ReportDataset

_HEADER_FILL = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="0F172A")
_SUBTITLE_FONT = Font(name="Calibri", size=10, italic=True, color="475569")
_TOTAL_FILL = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
_TOTAL_FONT = Font(name="Calibri", size=11, bold=True, color="0F172A")
_ZEBRA_FILL = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
_THIN = Side(style="thin", color="CBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)

_GREEN_FILL = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
_GREEN_FONT = Font(color="166534", bold=True)
_AMBER_FILL = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
_AMBER_FONT = Font(color="92400E", bold=True)
_RED_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
_RED_FONT = Font(color="991B1B", bold=True)

RAW_HEADERS = [
    "Source File", "Source Table", "Source Row", "Employee ID", "Employee Name",
    "Department", "Period", "KPI Name", "Target", "Actual", "Unit", "Status", "Rejection Reason",
]
CLEANED_HEADERS = [
    "Employee ID", "Employee Name", "Employee Key", "Department", "Period", "KPI Name",
    "Target", "Actual", "Unit", "Achievement %", "Variance", "Variance %",
    "Formula Status", "Record Status", "Source File", "Source Table", "Source Row",
]
EMP_HEADERS = [
    "Employee Key", "Employee ID", "Employee Name", "Department", "Records",
    "Total Target", "Total Actual", "Total Variance", "Avg Achievement %", "Flagged",
]
DEPT_HEADERS = [
    "Department", "Employees", "Records", "Total Target", "Total Actual",
    "Total Variance", "Avg Achievement %", "Flagged",
]
KPI_HEADERS = [
    "KPI Name", "Records", "Total Target", "Total Actual",
    "Avg Achievement %", "Min Achievement %", "Max Achievement %", "Flagged",
]
MONTH_HEADERS = [
    "Month", "Records", "Total Target", "Total Actual", "Total Variance", "Avg Achievement %",
]
QUALITY_HEADERS = [
    "Severity", "Code", "Source File", "Source Table", "Source Row", "Field", "Raw Value", "Message",
]

_FORMULA_PREFIXES = ("=", "+", "-", "@")


def _safe_cell(val: Any) -> Any:
    """Prevent spreadsheet formula injection on untrusted text cells."""
    if isinstance(val, str) and val.startswith(_FORMULA_PREFIXES):
        return "'" + val
    return val


def _apply_achievement_cf(ws: Any, col_letter: str, start_row: int, end_row: int) -> None:
    if end_row < start_row:
        return
    rng = f"{col_letter}{start_row}:{col_letter}{end_row}"
    ws.conditional_formatting.add(rng, CellIsRule(operator="greaterThanOrEqual", formula=["100"], fill=_GREEN_FILL, font=_GREEN_FONT))
    ws.conditional_formatting.add(rng, CellIsRule(operator="between", formula=["80", "99.9999"], fill=_AMBER_FILL, font=_AMBER_FONT))
    ws.conditional_formatting.add(rng, CellIsRule(operator="lessThan", formula=["80"], fill=_RED_FILL, font=_RED_FONT))


def _apply_severity_cf(ws: Any, start_row: int, end_row: int) -> None:
    if end_row < start_row:
        return
    rng = f"A{start_row}:A{end_row}"
    ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"error"'], fill=_RED_FILL, font=_RED_FONT))
    ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"warning"'], fill=_AMBER_FILL, font=_AMBER_FONT))


def _set_widths(ws: Any, headers: list[str], sample_rows: list[list[Any]]) -> None:
    for idx, h in enumerate(headers, start=1):
        max_len = len(str(h))
        for r in sample_rows[:200]:
            if idx - 1 < len(r) and r[idx - 1] is not None:
                max_len = max(max_len, len(str(r[idx - 1])))
        ws.column_dimensions[get_column_letter(idx)].width = max(11, min(42, max_len + 3))


def _write_table_sheet(
    wb: Workbook,
    sheet_name: str,
    headers: list[str],
    rows: list[list[Any]],
    *,
    write_only: bool,
    title: str | None = None,
    branding: str | None = None,
    ach_col_idx: int | None = None,
    float_cols: tuple[int, ...] = (),
    sum_cols: tuple[int, ...] = (),
    avg_cols: tuple[int, ...] = (),
    is_quality: bool = False,
) -> None:
    ws = wb.create_sheet(title=sheet_name)
    _set_widths(ws, headers, rows)
    for col_i in float_cols:
        ws.column_dimensions[get_column_letter(col_i)].number_format = "#,##0.00"

    header_row_num = 1
    if title:
        header_row_num = 4
        if write_only:
            c1 = WriteOnlyCell(ws, value=title)
            c1.font = _TITLE_FONT
            c2 = WriteOnlyCell(ws, value=branding or "")
            c2.font = _SUBTITLE_FONT
            ws.append([c1])
            ws.append([c2])
            ws.append([])
        else:
            ws["A1"] = title
            ws["A1"].font = _TITLE_FONT
            ws["A2"] = branding or ""
            ws["A2"].font = _SUBTITLE_FONT

    # Header row
    if write_only:
        hcells = []
        for h in headers:
            c = WriteOnlyCell(ws, value=h)
            c.fill = _HEADER_FILL
            c.font = _HEADER_FONT
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = _BORDER
            hcells.append(c)
        ws.append(hcells)
    else:
        for col_i, h in enumerate(headers, start=1):
            c = ws.cell(row=header_row_num, column=col_i, value=h)
            c.fill = _HEADER_FILL
            c.font = _HEADER_FONT
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = _BORDER

    data_start = header_row_num + 1
    data_end = data_start + len(rows) - 1
    last_col = get_column_letter(len(headers))

    # Data rows
    if write_only:
        if len(rows) <= 5000:
            # Small/summary sheets inside a large workbook still get full per-cell styling.
            for offset, r in enumerate(rows):
                zebra = offset % 2 == 1
                rcells = []
                for v in r:
                    c = WriteOnlyCell(ws, value=_safe_cell(v))
                    if zebra:
                        c.fill = _ZEBRA_FILL
                    c.border = _BORDER
                    if isinstance(v, float):
                        c.number_format = "#,##0.00"
                    rcells.append(c)
                ws.append(rcells)
        else:
            # Large sheets (>5,000 rows): stream raw values for speed/memory and apply
            # zero-overhead conditional-formatting zebra striping + column number formats.
            for r in rows:
                ws.append([_safe_cell(v) for v in r])
            if data_end >= data_start:
                parity = data_start % 2
                ws.conditional_formatting.add(
                    f"A{data_start}:{last_col}{data_end}",
                    FormulaRule(formula=[f"MOD(ROW(),2)={1 - parity}"], fill=_ZEBRA_FILL),
                )
    else:
        for offset, r in enumerate(rows):
            rnum = data_start + offset
            zebra = offset % 2 == 1
            for col_i, v in enumerate(r, start=1):
                c = ws.cell(row=rnum, column=col_i, value=_safe_cell(v))
                if zebra:
                    c.fill = _ZEBRA_FILL
                c.border = _BORDER
                if isinstance(v, float):
                    c.number_format = "#,##0.00"

    # Optional Totals row with real Excel formulas (only on summary sheets where formulas add value)
    if rows and (sum_cols or avg_cols):
        total_row_num = data_end + 1
        total_vals: list[Any] = []
        for col_i in range(1, len(headers) + 1):
            col_l = get_column_letter(col_i)
            if col_i == 1:
                total_vals.append("Total / Average")
            elif col_i in sum_cols:
                total_vals.append(f"=SUM({col_l}{data_start}:{col_l}{data_end})")
            elif col_i in avg_cols:
                total_vals.append(f"=AVERAGE({col_l}{data_start}:{col_l}{data_end})")
            else:
                total_vals.append(None)
        if write_only:
            tcells = []
            for col_i, v in enumerate(total_vals, start=1):
                c = WriteOnlyCell(ws, value=v)
                c.fill = _TOTAL_FILL
                c.font = _TOTAL_FONT
                c.border = _BORDER
                if col_i in sum_cols or col_i in avg_cols:
                    c.number_format = "#,##0.00"
                tcells.append(c)
            ws.append(tcells)
        else:
            for col_i, v in enumerate(total_vals, start=1):
                c = ws.cell(row=total_row_num, column=col_i, value=v)
                c.fill = _TOTAL_FILL
                c.font = _TOTAL_FONT
                c.border = _BORDER
                if col_i in sum_cols or col_i in avg_cols:
                    c.number_format = "#,##0.00"

    # Frozen header + AutoFilter + Conditional formatting
    ws.freeze_panes = f"A{data_start}"
    ws.auto_filter.ref = f"A{header_row_num}:{last_col}{max(header_row_num, data_end)}"
    if ach_col_idx is not None:
        _apply_achievement_cf(ws, get_column_letter(ach_col_idx), data_start, data_end)
    if is_quality:
        _apply_severity_cf(ws, data_start, data_end)


def generate_excel_workbook(
    dataset: ReportDataset,
    output_path: Path,
    config: ReportConfig | None = None,
) -> Path:
    """Write a formatted multi-sheet KPI workbook to output_path."""
    cfg = config or ReportConfig()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    selected = set(cfg.sheets or ALL_SHEETS)

    # Use openpyxl write_only mode for large datasets (> 5,000 rows) to stay fast & low-memory.
    write_only = dataset.total_records > 5000
    wb = Workbook(write_only=write_only)
    if not write_only and wb.active is not None:
        wb.remove(wb.active)

    if "Raw_Data" in selected:
        _write_table_sheet(wb, "Raw_Data", RAW_HEADERS, dataset.raw_rows, write_only=write_only, float_cols=(9, 10))
    if "Cleaned_Data" in selected:
        _write_table_sheet(
            wb, "Cleaned_Data", CLEANED_HEADERS, dataset.cleaned_rows,
            write_only=write_only, ach_col_idx=10, float_cols=(7, 8, 10, 11, 12),
        )
    if "Employee_Summary" in selected:
        _write_table_sheet(
            wb, "Employee_Summary", EMP_HEADERS, dataset.employee_summary,
            write_only=write_only, title=f"{cfg.title} — Employee Summary", branding=cfg.branding_text,
            ach_col_idx=9, float_cols=(6, 7, 8, 9), sum_cols=(5, 6, 7, 8, 10), avg_cols=(9,),
        )
    if "Department_Summary" in selected:
        _write_table_sheet(
            wb, "Department_Summary", DEPT_HEADERS, dataset.department_summary,
            write_only=write_only, title=f"{cfg.title} — Department Summary", branding=cfg.branding_text,
            ach_col_idx=7, float_cols=(4, 5, 6, 7), sum_cols=(2, 3, 4, 5, 6, 8), avg_cols=(7,),
        )
    if "KPI_Analysis" in selected:
        _write_table_sheet(
            wb, "KPI_Analysis", KPI_HEADERS, dataset.kpi_analysis,
            write_only=write_only, title=f"{cfg.title} — KPI Analysis", branding=cfg.branding_text,
            ach_col_idx=5, float_cols=(3, 4, 5, 6, 7), sum_cols=(2, 3, 4, 8), avg_cols=(5,),
        )
    if "Monthly_Trends" in selected:
        _write_table_sheet(
            wb, "Monthly_Trends", MONTH_HEADERS, dataset.monthly_trends,
            write_only=write_only, title=f"{cfg.title} — Monthly Trends", branding=cfg.branding_text,
            ach_col_idx=6, float_cols=(3, 4, 5, 6), sum_cols=(2, 3, 4, 5), avg_cols=(6,),
        )
    if "Dashboard_Data" in selected:
        _write_table_sheet(
            wb, "Dashboard_Data", ["Metric", "Value"], dataset.dashboard_kpis,
            write_only=write_only, title=f"{cfg.title} — Dashboard Data", branding=cfg.branding_text,
        )
    if "Data_Quality_Report" in selected:
        _write_table_sheet(
            wb, "Data_Quality_Report", QUALITY_HEADERS, dataset.quality_rows,
            write_only=write_only, title=f"{cfg.title} — Data Quality Report", branding=cfg.branding_text,
            is_quality=True,
        )

    wb.save(str(output_path))
    return output_path
