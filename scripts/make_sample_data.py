"""Generate the synthetic sample files in resources/sample_data/.

Everything here is FAKE: invented names ("Testperson", "Sampleton", ...), invented IDs,
invented numbers. No real employee data. Run from the repository root:

    cd backend && uv run --group samples python ../scripts/make_sample_data.py

The generator also writes resources/sample_data/expected.json, which the test suite
compares against what the parsers actually return.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "resources" / "sample_data"
OUT.mkdir(parents=True, exist_ok=True)

PEOPLE = [
    ("E1001", "Asha Testperson", "Sales"),
    ("E1002", "Ravi Sampleton", "Sales"),
    ("E1003", "Mei Demoworth", "Support"),
    ("E1004", "Luis Fakeman", "Support"),
    ("E1005", "Zoe Placeholder", "Quality"),
    ("E1006", "Omar Mockridge", "Quality"),
    ("E1007", "Nina Syntheta", "Sales"),
    ("E1008", "Tomas Exampleby", "Support"),
    ("E1009", "Priya Dummyson", "Quality"),
    ("E1010", "Jonas Notreal", "Sales"),
]

expected: dict[str, dict] = {}


def expect(name: str, kind: str, tables: list[tuple[str, int, int]], warnings: list[str] | None = None,
           text_contains: list[str] | None = None) -> None:
    expected[name] = {
        "kind": kind,
        "tables": [{"name": n, "rows": r, "columns": c} for n, r, c in tables],
        "warnings": sorted(warnings or []),
        "text_contains": text_contains or [],
    }


# --------------------------------------------------------------------------- CSV
def csv_files() -> None:
    # 1. "Emp ID" naming, clean UTF-8, one duplicate employee-month row.
    lines = ["Emp ID,Employee Name,Department,Month,KPI Name,Target,Actual"]
    for i, (eid, name, dept) in enumerate(PEOPLE):
        lines.append(f"{eid},{name},{dept},2026-01,Revenue Index,100,{80 + i * 3}")
    lines.append("E1003,Mei Demoworth,Support,2026-01,Revenue Index,100,89")  # duplicate employee/month
    lines.append("E1004,Luis Fakeman,Support,2026-02,Revenue Index,100,")  # missing Actual
    (OUT / "kpi_q1_emp_id.csv").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
    expect("kpi_q1_emp_id.csv", "csv", [("kpi_q1_emp_id", 13, 7)])

    # 2. "Employee Code" naming, semicolons, Windows-1252 accents, mixed date formats, "1,250.50" text numbers.
    rows = [
        ("Employee Code", "Full Name", "Dept", "Period", "Metric", "Goal", "Result"),
        ("E1001", "Asha Testperson", "Sales", "15/04/2026", "Revenue", "1,250.50", "1,300.00"),
        ("E1002", "JosÃ© Sampleton", "Sales", "2026-04-15", "Revenue", "1,250.50", "980.25"),
        ("E1003", "Mei Demoworth", "Support", "Apr 15, 2026", "Tickets", "200", "215"),
        ("E1004", "LuÃ­s Fakeman", "Support", "04-15-26", "Tickets", "200", ""),
        ("E1005", "ZoÃ« Placeholder", "Quality", "15.04.2026", "Score", "90", "93,5"),
        ("E1006", "Omar Mockridge", "Quality", "2026/04/15", "Score", "90", "N/A"),
        ("E1007", "Nina Syntheta", "Sales", "15 April 2026", "Revenue", "1,250.50", "1,410.75"),
        ("E1008", "TomÃ¡s Exampleby", "Support", "20260415", "Tickets", "200", "190"),
        ("E1009", "Priya Dummyson", "Quality", "15/04/2026", "Score", "90", "88"),
        ("E1010", "Jonas Notreal", "Sales", "", "Revenue", "1,250.50", "1,100.00"),
    ]
    (OUT / "kpi_q2_employee_code.csv").write_bytes(
        ("\r\n".join(";".join(r) for r in rows) + "\r\n").encode("cp1252")
    )
    expect("kpi_q2_employee_code.csv", "csv", [("kpi_q2_employee_code", 11, 7)], ["ENCODING_FALLBACK"])

    # 3. "Staff No" naming, UTF-8 with BOM, duplicate with different case/space, "95%" and " 80 " text numbers,
    #    N/A markers, and one ragged row with an extra trailing field.
    rows3 = [
        '"Staff No","Name","Team","Date","Indicator","Target","Achieved"',
        '"E1001","Asha Testperson","Sales","2026-07-01","Revenue","100","95%"',
        '"E1002","Ravi Sampleton","Sales","2026-07-01","Revenue","100"," 80 "',
        '"e1003 ","Mei Demoworth","Support","2026-07-02","Tickets","200","N/A"',
        '"E1003","Mei Demoworth","Support","2026-07-02","Tickets","200","210"',
        '"E1004","Luis Fakeman","Support","","Tickets","200","198"',
        '"E1005","Zoe Placeholder","Quality","2026-07-03","Score","90",""',
        '"E1006","Omar Mockridge","Quality","2026-07-03","Score","90","91","extra note"',
        '"E1007","Nina Syntheta","Sales","2026-07-04","Revenue","100","110%"',
        '"E1008","Tomas Exampleby","Support","2026-07-04","Tickets","200","-"',
    ]
    (OUT / "kpi_q3_staff_no.csv").write_bytes(b"\xef\xbb\xbf" + "\r\n".join(rows3).encode("utf-8") + b"\r\n")
    expect("kpi_q3_staff_no.csv", "csv", [("kpi_q3_staff_no", 10, 8)], ["RAGGED_ROWS"])


# --------------------------------------------------------------------------- XLSX / XLS
def xlsx_file() -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = "Quarterly KPI Summary (SYNTHETIC DATA)"
    ws.merge_cells("A1:G1")
    ws["A1"].font = Font(bold=True)
    for rng, text in (("B2:C2", "Sales"), ("D2:E2", "Support"), ("F2:G2", "Quality")):
        ws[rng.split(":")[0]] = text
        ws.merge_cells(rng)
    ws.append(["Staff No", "Sales Target", "Sales Actual", "Tickets Target", "Tickets Actual", "Score Target", "Score Actual"])
    for i, (eid, _n, _d) in enumerate(PEOPLE[:5]):
        ws.append([eid, 100, 90 + i, 200, 190 + i * 4, 90, 85 + i])

    q1 = wb.create_sheet("Q1 Data")
    q1.append(["Staff No", "Name", "Date", "KPI", "Target", "Actual"])
    data = [
        ("E1001", "Asha Testperson", dt.datetime(2026, 1, 15), "Revenue", 100, 96),
        ("E1002", "Ravi Sampleton", dt.datetime(2026, 1, 16), "Revenue", 100, 88),
        ("E1003", "Mei Demoworth", "16/01/2026", "Tickets", 200, 205),  # text date
        ("E1003", "Mei Demoworth", "16/01/2026", "Tickets", 200, 205),  # exact duplicate row
        ("E1004", "Luis Fakeman", "Jan 17, 2026", "Tickets", 200, None),  # missing Actual
        ("E1005", "Zoe Placeholder", dt.datetime(2026, 1, 18), "Score", 90, 93),
        ("E1006", "Omar Mockridge", "2026-01-18", "Score", 90, "91"),  # text-as-number
        ("E1007", "Nina Syntheta", dt.datetime(2026, 1, 19), "Revenue", 100, "1 05"),  # odd text
        ("E1008", "Tomas Exampleby", "19.01.2026", "Tickets", "200", 188),  # text target
        ("E1009", "Priya Dummyson", dt.datetime(2026, 1, 20), "Score", 90, 87),
        ("E1010", "Jonas Notreal", None, "Revenue", 100, 101),  # missing date
        ("e1001 ", "Asha Testperson", dt.datetime(2026, 1, 21), "Revenue", 100, 99),  # id variant of E1001
    ]
    for row in data:
        q1.append(list(row))
    for r in range(2, q1.max_row + 1):  # force a few numbers to be stored as TEXT cells
        if q1.cell(r, 5).value == "200":
            q1.cell(r, 5).number_format = "@"

    notes = wb.create_sheet("Notes")
    for line in ("Prepared by: SYNTHETIC GENERATOR", "Targets reset on 1 January.", "Values are fake."):
        notes.append([line])

    lookup = wb.create_sheet("Lookup")
    lookup.append(["Dept Code", "Dept Name"])
    for row in (("S", "Sales"), ("U", "Support"), ("Q", "Quality")):
        lookup.append(list(row))
    lookup.sheet_state = "hidden"
    wb.save(OUT / "kpi_report_multisheet.xlsx")
    expect(
        "kpi_report_multisheet.xlsx",
        "xlsx",
        [("Summary", 8, 7), ("Q1 Data", 13, 6), ("Notes", 3, 1), ("Lookup", 4, 2)],
        ["HIDDEN_SHEET", "MERGED_CELLS"],
    )


def xls_file() -> None:
    import xlwt

    wb = xlwt.Workbook()
    a = wb.add_sheet("2012 Results")
    for c, h in enumerate(["Emp No", "Name", "Region", "Target", "Actual"]):
        a.write(0, c, h)
    for r, (eid, name, _d) in enumerate(PEOPLE[:6], start=1):
        a.write(r, 0, eid)
        a.write(r, 1, name)
        a.write(r, 2, ["North", "South", "East"][r % 3])
        a.write(r, 3, 100)
        a.write(r, 4, 70 + r * 5)
    b = wb.add_sheet("Targets")
    for c, h in enumerate(["Region", "Target"]):
        b.write(0, c, h)
    for r, reg in enumerate(["North", "South", "East"], start=1):
        b.write(r, 0, reg)
        b.write(r, 1, 100 * r)
    wb.save(str(OUT / "kpi_legacy_2012.xls"))
    expect("kpi_legacy_2012.xls", "xls", [("2012 Results", 7, 5), ("Targets", 4, 2)])


# --------------------------------------------------------------------------- DOCX
def docx_file() -> None:
    from docx import Document

    doc = Document()
    doc.add_heading("Performance Review (SYNTHETIC DATA)", level=1)
    doc.add_paragraph("This review covers the first quarter. All names and numbers are fictional.")
    t1 = doc.add_table(rows=5, cols=3)
    t1.style = "Table Grid"
    t1.cell(0, 0).merge(t1.cell(0, 1))
    t1.cell(0, 0).text = "Employee Details"
    t1.cell(0, 2).text = "Rating"
    for c, h in enumerate(["Emp ID", "Name", "Score"]):
        t1.cell(1, c).text = h
    for r, (eid, name, _d) in enumerate(PEOPLE[:3], start=2):
        t1.cell(r, 0).text = eid
        t1.cell(r, 1).text = name
        t1.cell(r, 2).text = str(80 + r)
    doc.add_paragraph("Targets for next quarter are listed below.")
    t2 = doc.add_table(rows=4, cols=4)
    t2.style = "Table Grid"
    for c, h in enumerate(["Region", "Q2 Target", "Q3 Target", "Owner"]):
        t2.cell(0, c).text = h
    for r, reg in enumerate(["North", "South", "East"], start=1):
        t2.cell(r, 0).text = reg
        t2.cell(r, 1).text = str(100 * r)
        t2.cell(r, 2).text = str(110 * r)
        t2.cell(r, 3).text = PEOPLE[r][1]
    doc.add_paragraph("End of document.")
    doc.save(OUT / "performance_review.docx")
    expect(
        "performance_review.docx", "docx",
        [("Table 1", 5, 3), ("Table 2", 4, 4)],
        ["MERGED_CELLS"],
        ["Performance Review", "End of document"],
    )


# --------------------------------------------------------------------------- PDF
def pdf_files() -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    grid = TableStyle([("GRID", (0, 0), (-1, -1), 0.8, colors.black), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)])
    story = [Paragraph("KPI Table Report (SYNTHETIC DATA)", styles["Title"]), Spacer(1, 12)]
    t1 = Table([["Staff No", "Name", "Target", "Actual"]] + [[e, n, "100", str(85 + i)] for i, (e, n, _d) in enumerate(PEOPLE[:5])])
    t1.setStyle(grid)
    story += [t1, PageBreak(), Paragraph("Page two: regional targets", styles["Heading2"])]
    t2 = Table([["Region", "Target", "Owner"], ["North", "100", PEOPLE[0][1]], ["South", "200", PEOPLE[1][1]], ["East", "300", PEOPLE[2][1]]])
    t2.setStyle(grid)
    story += [t2, Spacer(1, 12), Paragraph("End of report.", styles["Normal"])]
    SimpleDocTemplate(str(OUT / "kpi_table_text.pdf"), pagesize=A4).build(story)
    expect(
        "kpi_table_text.pdf", "pdf",
        [("Page 1 table 1", 6, 4), ("Page 2 table 1", 4, 3)],
        [],
        ["KPI Table Report", "End of report"],
    )

    # Scanned (image-only) PDF and PNG: text drawn into a bitmap, no text layer at all.
    from PIL import Image, ImageDraw, ImageFont

    def page_image(title: str, rows: list[list[str]]) -> Image.Image:
        img = Image.new("L", (1654, 2339), 255)  # A4 at 200 dpi
        d = ImageDraw.Draw(img)
        big, body = ImageFont.load_default(size=64), ImageFont.load_default(size=44)
        d.text((120, 140), title, font=big, fill=0)
        xs = [120, 520, 1000, 1300]
        for r, row in enumerate(rows):
            for x, cell in zip(xs, row):
                d.text((x, 360 + r * 90), cell, font=body, fill=0)
        return img

    rows = [["Staff No", "Name", "Target", "Actual"]] + [[e, n.split()[0], "100", str(88 + i)] for i, (e, n, _d) in enumerate(PEOPLE[:5])]
    img = page_image("SCANNED KPI REPORT", rows)
    img.save(OUT / "kpi_scanned.pdf", "PDF", resolution=200.0)
    expect("kpi_scanned.pdf", "pdf", [("Page 1 table 1 (OCR)", 6, 4)], ["OCR_USED", "OCR_TABLE_INFERRED"], ["SCANNED KPI REPORT", "E1001"])

    note = Image.new("L", (1400, 700), 255)
    d = ImageDraw.Draw(note)
    f = ImageFont.load_default(size=52)
    for i, line in enumerate(["Quarterly review note", "Targets were raised by ten percent.", "Approved by the synthetic manager."]):
        d.text((80, 100 + i * 120), line, font=f, fill=0)
    note.save(OUT / "scanned_note.png")
    expect("scanned_note.png", "image", [], ["OCR_USED"], ["Quarterly review note", "synthetic manager"])


# --------------------------------------------------------------------------- SQLite / SQL
def sqlite_and_sql() -> None:
    path = OUT / "hr_export.sqlite"
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE employees (emp_id TEXT PRIMARY KEY, full_name TEXT NOT NULL, department TEXT, hire_date TEXT, manager_id TEXT, photo BLOB);
        CREATE TABLE kpi_results (id INTEGER PRIMARY KEY, emp_id TEXT REFERENCES employees(emp_id), period TEXT, kpi TEXT, target REAL, actual REAL);
        CREATE INDEX idx_kpi_emp ON kpi_results(emp_id);
        CREATE VIEW v_latest AS SELECT emp_id, MAX(period) AS last_period FROM kpi_results GROUP BY emp_id;
        """
    )
    for i, (eid, name, dept) in enumerate(PEOPLE[:8]):
        con.execute("INSERT INTO employees VALUES (?,?,?,?,?,?)",
                    (eid, name, dept, f"2020-0{(i % 9) + 1}-15", "E1001" if i else None, b"\x89PNG-fake" if i == 2 else None))
    for n in range(12):
        eid = PEOPLE[n % 8][0]
        con.execute("INSERT INTO kpi_results (emp_id, period, kpi, target, actual) VALUES (?,?,?,?,?)",
                    (eid, f"2026-0{(n % 3) + 1}", "Revenue Index", 100.0, 80.0 + n * 2 if n != 5 else None))
    con.commit()
    con.close()
    expect("hr_export.sqlite", "sqlite", [("employees", 8, 6), ("kpi_results", 12, 6)], ["VIEWS_NOT_READ"])

    # SQL dump (text). Contains DROP and PRAGMA on purpose: they must be reported, never executed.
    out = ["-- Synthetic dump (FAKE DATA)", "PRAGMA foreign_keys=OFF;", "BEGIN TRANSACTION;",
           "DROP TABLE IF EXISTS employees;",
           "CREATE TABLE employees (emp_id TEXT PRIMARY KEY, full_name TEXT NOT NULL, department TEXT, note TEXT);"]
    for eid, name, dept in PEOPLE[:8]:
        note = "O'Brien-style quote" if eid == "E1002" else "NULL"
        out.append("INSERT INTO employees (emp_id, full_name, department, note) VALUES ('%s','%s','%s',%s);"
                   % (eid, name, dept, "'O''Brien-style quote'" if eid == "E1002" else "NULL"))
        _ = note
    out.append("DROP TABLE IF EXISTS kpi_results;")
    out.append("CREATE TABLE kpi_results (id INTEGER PRIMARY KEY, emp_id TEXT, period TEXT, target REAL, actual REAL);")
    out.append("INSERT INTO kpi_results VALUES " + ",\n".join(
        f"({n + 1},'{PEOPLE[n % 8][0]}','2026-0{(n % 3) + 1}',100.0,{80 + n * 2}.5)" for n in range(12)) + ";")
    out.append("COMMIT;")
    (OUT / "hr_export.sql").write_text("\n".join(out) + "\n", encoding="utf-8")
    expect("hr_export.sql", "sql", [("employees", 8, 4), ("kpi_results", 12, 5)], ["DESTRUCTIVE_SQL", "PRAGMA_SQL"])


# --------------------------------------------------------------------------- JSON / TXT
def json_and_txt() -> None:
    targets = [
        {"employee": {"id": eid, "name": name}, "targets": {"sales": 100 + i, "tickets": 200}, "tags": ["synthetic", dept.lower()], "active": i % 4 != 3}
        for i, (eid, name, dept) in enumerate(PEOPLE[:6])
    ]
    (OUT / "team_targets.json").write_text(json.dumps(targets, indent=2), encoding="utf-8")
    expect("team_targets.json", "json", [("$", 6, 6)])

    nested = {
        "period": "2026-Q1",
        "generated_by": "synthetic generator",
        "department_results": [{"department": d, "headcount": 3 + i, "achievement_pct": 90.5 + i} for i, d in enumerate(["Sales", "Support", "Quality"])],
        "company_summary": {"headcount": 10, "achievement_pct": 92.25},
    }
    (OUT / "nested_kpi.json").write_text(json.dumps(nested, indent=2), encoding="utf-8")
    expect("nested_kpi.json", "json", [("department_results", 3, 3), ("company_summary", 1, 2), ("other_fields", 1, 2)])

    (OUT / "meeting_notes.txt").write_text(
        "Weekly KPI sync (SYNTHETIC)\n"
        "Attendees: Asha Testperson, Ravi Sampleton\n"
        "\n"
        "1. Revenue is behind target in the north region.\n"
        "2. Support tickets closed within SLA: 94 percent.\n"
        "3. Action: review the Q2 targets next week.\n",
        encoding="utf-8",
    )
    expect("meeting_notes.txt", "txt", [], [], ["Weekly KPI sync", "Action: review"])

    pipe = ["Staff No|Name|Target|Actual"] + [f"{e}|{n}|100|{85 + i}" for i, (e, n, _d) in enumerate(PEOPLE[:6])]
    (OUT / "targets_pipe.txt").write_text("\n".join(pipe) + "\n", encoding="utf-8")
    expect("targets_pipe.txt", "txt", [("Table 1", 7, 4)], ["TABLE_INFERRED"])


def main() -> int:
    csv_files()
    xlsx_file()
    xls_file()
    docx_file()
    pdf_files()
    sqlite_and_sql()
    json_and_txt()
    (OUT / "expected.json").write_text(json.dumps({"files": expected}, indent=2, sort_keys=True), encoding="utf-8")
    print(f"Wrote {len(expected)} sample files to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

