# Canonical KPI Schema (M3)

Every ingested table mapped into the KPI engine is normalized into this standard record format before validation, consolidation, and formula calculation.

## Standard KPI Record

| Field | Type | Required | Normalization & Notes |
|---|---|---|---|
| `employee_id` | `string \| null` | One of `employee_id` or `employee_name` | Trimmed, uppercased (e.g. `"e1003 "` → `"E1003"`). Primary key for employee matching. |
| `employee_name` | `string \| null` | One of `employee_id` or `employee_name` | Trimmed, internal whitespace collapsed. Used as secondary identity key when `employee_id` is absent; ambiguous matches are flagged, never auto-merged. |
| `department` | `string \| null` | No | Trimmed, whitespace collapsed. Conflicting departments for the same employee across rows/files are flagged (`INCONSISTENT_DEPARTMENT`). |
| `period` | `string \| null` | No (flagged if missing) | Normalized to ISO date `YYYY-MM-DD`, month `YYYY-MM`, or quarter `YYYY-QN`. |
| `kpi_name` | `string \| null` | No | Normalized metric/indicator name (e.g. `"Revenue"`, `"Tickets"`, `"Score"`). When a table has no metric column, defaults to the target/actual column label or table name. |
| `target` | `number \| null` | No (flagged if missing or `0`) | Parsed float; thousand separators, currency symbols, and `%` suffixes stripped and logged. |
| `actual` | `number \| null` | No (flagged if missing) | Parsed float; same cleaning rules as `target`. |
| `unit` | `string \| null` | No | Normalized unit (e.g. `"%"`, `"USD"`, `"EUR"`, `"GBP"`), taken from a mapped unit column or inferred from symbols on `target`/`actual`. |
| `source_file` | `string` | Yes | Display name of the imported file (lineage). |
| `source_table` | `string` | Yes | Sheet, table, or section name within the source file (lineage). |
| `source_row` | `integer` | Yes | 1-based row number in the source table (lineage). |

## Derived & Lineage Fields (stored alongside each record)

- `import_id`: foreign key to `imported_files.id`.
- `canonical_employee_key`: resolved employee identifier (`employee_id` if known or uniquely matched by name; `null` if ambiguous or unidentified).
- `status`: `"valid"` | `"flagged"` | `"rejected"`. **No source data row is ever silently dropped.** Rejected rows remain stored with `rejection_reason` and a matching entry in `data_quality_issues`.
- `kpi_values`: JSON map of formula key → `{ value, status, note }`, where `status` is one of `"ok"`, `"div_by_zero"`, `"missing_input"`, or `"error"`.

## Default Formulas

| Key | Label | Expression | Unit |
|---|---|---|---|
| `achievement_pct` | Achievement % | `Actual / Target * 100` | `%` |
| `variance` | Variance | `Actual - Target` | _(none)_ |
| `variance_pct` | Variance % | `(Actual - Target) / Target * 100` | `%` |

All formulas are evaluated by a safe AST-based expression evaluator (`backend/app/analytics/formulas.py`); `eval` and `exec` are never used.
