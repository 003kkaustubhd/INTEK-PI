# Synthetic Sample Data (`resources/sample_data/`)

All files in this folder are **100% synthetic** (invented names such as "Asha Testperson", "Ravi Sampleton", invented IDs `E1001`–`E1010`, and invented KPI numbers). No real employee data is included.

Regenerate all files and `expected.json` from the repository root:

```bash
cd backend && uv run --group samples python ../scripts/make_sample_data.py
```

## File inventory and expected parse results

| File | Format | Characteristics / intentional mess | Expected tables (rows × cols) | Expected warnings |
|---|---|---|---|---|
| `kpi_q1_emp_id.csv` | CSV | UTF-8, `"Emp ID"` column naming, one duplicate employee-month row, one missing `Actual` value | `kpi_q1_emp_id` (13 × 7) | _(none)_ |
| `kpi_q2_employee_code.csv` | CSV | Semicolon-delimited, Windows-1252 accented names, `"Employee Code"` naming, mixed date formats, comma-formatted numbers (`1,250.50`, `93,5`), `N/A` | `kpi_q2_employee_code` (11 × 7) | `ENCODING_FALLBACK` |
| `kpi_q3_staff_no.csv` | CSV | UTF-8 with BOM, `"Staff No"` naming, ID case/whitespace duplicate (`"e1003 "`), `"95%"` / `" 80 "` text numbers, one ragged row with an extra trailing field | `kpi_q3_staff_no` (10 × 8) | `RAGGED_ROWS` |
| `kpi_report_multisheet.xlsx` | XLSX | Multi-sheet workbook: `Summary` (merged title + merged group headers), `Q1 Data` (mixed real/text dates, text-formatted numbers, duplicate row, missing values), `Notes` (text), hidden `Lookup` sheet | `Summary` (8 × 7), `Q1 Data` (13 × 6), `Notes` (3 × 1), `Lookup` (4 × 2) | `HIDDEN_SHEET`, `MERGED_CELLS` |
| `kpi_legacy_2012.xls` | XLS | Legacy BIFF Excel workbook with two sheets | `2012 Results` (7 × 5), `Targets` (4 × 2) | _(none)_ |
| `performance_review.docx` | DOCX | Headings, paragraphs, and two tables; Table 1 has horizontally merged header cells | `Table 1` (5 × 3), `Table 2` (4 × 4) | `MERGED_CELLS` |
| `kpi_table_text.pdf` | PDF (text) | Two-page text PDF with ruled tables and headings | `Page 1 table 1` (6 × 4), `Page 2 table 1` (4 × 3) | _(none)_ |
| `kpi_scanned.pdf` | PDF (scanned) | Image-only PDF (200 DPI bitmap, no text layer) containing a 6 × 4 KPI table; requires Tesseract OCR | `Page 1 table 1 (OCR)` (6 × 4) | `OCR_USED`, `OCR_TABLE_INFERRED` |
| `scanned_note.png` | Image (PNG) | Scanned review note image; requires Tesseract OCR | _(none; text only)_ | `OCR_USED` |
| `hr_export.sqlite` | SQLite | Two tables (`employees` with BLOB photo column, `kpi_results`), index, and a view (`v_latest`, never executed) | `employees` (8 × 6), `kpi_results` (12 × 6) | `VIEWS_NOT_READ` |
| `hr_export.sql` | SQL dump | Text SQL dump with `PRAGMA`, `DROP TABLE`, `CREATE TABLE`, single- and multi-row `INSERT`s, escaped quotes (`O''Brien`); inspected only, never executed | `employees` (8 × 4), `kpi_results` (12 × 5) | `DESTRUCTIVE_SQL`, `PRAGMA_SQL` |
| `team_targets.json` | JSON | Top-level array of nested employee target objects with lists and booleans | `$` (6 × 6) | _(none)_ |
| `nested_kpi.json` | JSON | Top-level object with an array (`department_results`), a summary object (`company_summary`), and scalar metadata (`period`, `generated_by` → `other_fields`) | `department_results` (3 × 3), `company_summary` (1 × 2), `other_fields` (1 × 2) | _(none)_ |
| `meeting_notes.txt` | TXT | Plain-text meeting notes with no tabular structure | _(none; text only)_ | _(none)_ |
| `targets_pipe.txt` | TXT | Consistently pipe-delimited plain text inferred as a table | `Table 1` (7 × 4) | `TABLE_INFERRED` |

Machine-readable expectations used by `backend/tests/test_importers.py` are stored in [`expected.json`](expected.json).
