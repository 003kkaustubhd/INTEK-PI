"""Column detection, fuzzy/alias + value-type confidence scoring, and layout fingerprinting."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from app.importers.base import Cell, ParsedTable
from app.processors.cleaning import try_parse_date, try_parse_number
from app.processors.schema import CANONICAL_FIELDS

# Ordered aliases per canonical field. Exact normalized match gets high base confidence.
ALIASES: dict[str, tuple[str, ...]] = {
    "employee_id": (
        "employee id", "emp id", "employee code", "emp code", "emp no", "employee no",
        "staff no", "staff id", "staff code", "employee.id", "emp_id", "personnel id",
        "worker id", "badge id", "badge no",
    ),
    "employee_name": (
        "employee name", "full name", "staff name", "employee.name", "name", "owner",
        "person", "member", "associate", "worker name",
    ),
    "department": (
        "department", "dept", "team", "division", "region", "unit name", "group",
        "business unit", "dept name", "branch", "office",
    ),
    "period": (
        "period", "month", "date", "quarter", "reporting period", "report date",
        "review period", "fiscal period", "year", "week",
    ),
    "kpi_name": (
        "kpi", "kpi name", "metric", "indicator", "measure", "metric name", "kpi_name",
        "objective", "category",
    ),
    "target": (
        "target", "goal", "quota", "budget", "plan", "benchmark", "sales target",
        "targets.sales", "q1 target", "q2 target", "q3 target", "q4 target", "expected",
    ),
    "actual": (
        "actual", "result", "achieved", "score", "sales actual", "actuals",
        "performance", "attainment", "rating", "achievement_pct", "actual value",
    ),
    "unit": (
        "unit", "uom", "units", "currency", "measure unit", "unit of measure",
    ),
}

_NON_ALNUM = re.compile(r"[^a-z0-9.]+")
_ID_PATTERN = re.compile(r"^[A-Za-z]{1,4}[-_]?\d{2,}$")
_PERSON_NAME = re.compile(r"^[A-Za-z\u00C0-\u024F][A-Za-z\u00C0-\u024F'\-]+(?:\s+[A-Za-z\u00C0-\u024F][A-Za-z\u00C0-\u024F'\-]+)+$")


def normalize_header(raw: Cell) -> str:
    if raw is None:
        return ""
    s = str(raw).strip().lower().replace("_", " ")
    return _NON_ALNUM.sub(" ", s).strip()


def layout_fingerprint(headers: list[str], header_row: int) -> str:
    payload = json.dumps({"header_row": header_row, "headers": [normalize_header(h) for h in headers]}, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def detect_header_row(table: ParsedTable) -> int:
    """Choose the row that holds column headers (handles multi-row/merged spreadsheet headers)."""
    if table.has_named_columns or not table.rows:
        return 0
    best_idx = table.header_row_hint if table.header_row_hint is not None else 0
    best_score = -1.0
    limit = min(len(table.rows), 8)
    for i in range(limit):
        row = table.rows[i]
        non_empty = [c for c in row if c is not None and str(c).strip() != ""]
        if len(non_empty) < 2:
            continue
        # Count how many cells look like known KPI column headers.
        alias_hits = 0
        for c in non_empty:
            norm = normalize_header(c)
            if any(norm in aliases for aliases in ALIASES.values()):
                alias_hits += 1
        fill_ratio = len(non_empty) / max(1, table.column_count)
        score = alias_hits * 2.0 + fill_ratio
        if score > best_score:
            best_score = score
            best_idx = i
    return best_idx


def _name_score(norm_header: str, field_name: str) -> float:
    if not norm_header:
        return 0.0
    aliases = ALIASES[field_name]
    if norm_header in aliases:
        # Exact match; slightly higher for more specific multi-word aliases than generic ones like "owner".
        return 0.88 if norm_header in ("owner", "rating", "score", "region") else 0.94
    # Substring containment (e.g. "tickets target" contains "target")
    for alias in aliases:
        if len(alias) >= 4 and (alias in norm_header or norm_header in alias):
            return 0.72
    # Fuzzy match against canonical name and aliases
    best = SequenceMatcher(None, norm_header, field_name.replace("_", " ")).ratio()
    for alias in aliases:
        r = SequenceMatcher(None, norm_header, alias).ratio()
        if r > best:
            best = r
    return best * 0.78 if best >= 0.72 else 0.0


def _value_type_adjustment(samples: list[Cell], field_name: str) -> float:
    """Return a confidence adjustment in [-0.30, +0.12] based on actual column values."""
    vals = [v for v in samples if v is not None and str(v).strip() not in ("", "N/A", "n/a", "-", "null", "NULL")]
    if not vals:
        return 0.0
    n = len(vals)
    if field_name in ("target", "actual"):
        ok = sum(1 for v in vals if try_parse_number(v) is not None)
        ratio = ok / n
        if ratio >= 0.7:
            return 0.06
        if ratio < 0.3:
            return -0.35
        return -0.10
    if field_name == "period":
        ok = sum(1 for v in vals if try_parse_date(v) is not None)
        ratio = ok / n
        if ratio >= 0.6:
            return 0.06
        if ratio < 0.25:
            return -0.35
        return -0.10
    if field_name == "employee_id":
        id_like = sum(1 for v in vals if _ID_PATTERN.match(str(v).strip()))
        if id_like / n >= 0.6:
            return 0.06
        # Pure long sentences are not IDs
        avg_len = sum(len(str(v)) for v in vals) / n
        if avg_len > 25:
            return -0.30
        return 0.0
    if field_name == "employee_name":
        person_like = sum(1 for v in vals if _PERSON_NAME.match(str(v).strip()))
        num_like = sum(1 for v in vals if try_parse_number(v) is not None)
        if num_like / n >= 0.5:
            return -0.35
        if person_like / n >= 0.5:
            return 0.06
        return 0.0
    if field_name in ("department", "kpi_name", "unit"):
        num_like = sum(1 for v in vals if try_parse_number(v) is not None)
        if num_like / n >= 0.7:
            return -0.30
        return 0.04
    return 0.0


@dataclass
class MappingProposal:
    layout_key: str
    header_row: int
    headers: list[str]
    # Maps source column index (as string key for JSON) -> canonical field name
    mapping: dict[str, str] = field(default_factory=dict)
    # Maps source column index (str) -> confidence in [0.0, 1.0]
    confidences: dict[str, float] = field(default_factory=dict)
    min_confidence: float = 0.0
    is_kpi_table: bool = False
    reason: str = ""
    sample_rows: list[list[Cell]] = field(default_factory=list)


def detect_table_mapping(table: ParsedTable) -> MappingProposal:
    """Detect header row and propose canonical column mappings with confidence scores."""
    header_row = detect_header_row(table)
    if not table.rows or header_row >= len(table.rows):
        return MappingProposal(layout_key="", header_row=0, headers=[], is_kpi_table=False, reason="Table has no rows.")

    raw_headers = table.rows[header_row]
    headers = [str(h).strip() if h is not None and str(h).strip() else f"Column {i + 1}" for i, h in enumerate(raw_headers)]
    data_rows = table.rows[header_row + 1 : header_row + 51]
    lkey = layout_fingerprint(headers, header_row)

    if len(headers) < 2 or not data_rows:
        return MappingProposal(
            layout_key=lkey,
            header_row=header_row,
            headers=headers,
            is_kpi_table=False,
            reason="Fewer than 2 columns or no data rows.",
            sample_rows=data_rows[:5],
        )

    # Score every (col_idx, canonical_field) pair.
    candidates: list[tuple[float, int, str]] = []
    for idx, hdr in enumerate(headers):
        norm = normalize_header(hdr)
        col_samples = [r[idx] for r in data_rows if idx < len(r)]
        for field_name in CANONICAL_FIELDS:
            base = _name_score(norm, field_name)
            if base <= 0.0:
                continue
            adj = _value_type_adjustment(col_samples, field_name)
            score = max(0.0, min(1.0, round(base + adj, 3)))
            if score >= 0.45:
                candidates.append((score, idx, field_name))

    # Greedy assignment: highest confidence first; each column and each canonical field used at most once.
    candidates.sort(key=lambda x: (-x[0], x[1]))
    mapping: dict[str, str] = {}
    confidences: dict[str, float] = {}
    used_cols: set[int] = set()
    used_fields: set[str] = set()
    for score, idx, field_name in candidates:
        if idx in used_cols or field_name in used_fields:
            continue
        mapping[str(idx)] = field_name
        confidences[str(idx)] = score
        used_cols.add(idx)
        used_fields.add(field_name)

    has_metric = "target" in used_fields or "actual" in used_fields
    has_entity = "employee_id" in used_fields or "employee_name" in used_fields or "department" in used_fields
    is_kpi = has_metric and has_entity
    min_conf = min(confidences.values()) if confidences else 0.0
    reason = "" if is_kpi else "No KPI target/actual columns matched (non-KPI or reference table)."

    return MappingProposal(
        layout_key=lkey,
        header_row=header_row,
        headers=headers,
        mapping=mapping,
        confidences=confidences,
        min_confidence=min_conf,
        is_kpi_table=is_kpi,
        reason=reason,
        sample_rows=data_rows[:5],
    )
