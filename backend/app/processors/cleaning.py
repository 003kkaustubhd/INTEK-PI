"""Cleaning and normalization for dates, numbers, whitespace/case, and units. Every change is logged."""

from __future__ import annotations

import datetime as dt
import re

from app.importers.base import Cell
from app.processors.schema import CleaningChange

_SENTINELS = frozenset({"", "n/a", "na", "none", "null", "-", "--", "nil", "nan"})
_WS = re.compile(r"\s+")
_CURRENCY_PREFIX = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}
_QUARTER = re.compile(r"^(\d{4})[-/\s]?Q([1-4])$", re.I)
_YEAR_MONTH = re.compile(r"^(\d{4})[-/](\d{1,2})$")
_COMPACT_DATE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_THOUSAND_GROUP_US = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_EU_DECIMAL = re.compile(r"^[+-]?\d+,\d{1,2}$")
_PLAIN_NUMBER = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)$")

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%d.%m.%Y",
    "%d-%m-%Y",
    "%m-%d-%y",
    "%m/%d/%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %B %Y",
    "%d %b %Y",
)

_UNIT_MAP = {
    "%": "%",
    "pct": "%",
    "percent": "%",
    "percentage": "%",
    "$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
    "¥": "JPY",
    "jpy": "JPY",
}


def try_parse_number(raw: Cell) -> tuple[float, str | None, str | None] | None:
    """Attempt to parse a cell into (float_value, extracted_unit, rule_name). Returns None if invalid."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw), None, None
    s = str(raw).strip()
    if s.lower() in _SENTINELS:
        return None

    unit: str | None = None
    rules: list[str] = []
    if s != str(raw):
        rules.append("trim_whitespace")

    if s and s[0] in _CURRENCY_PREFIX:
        unit = _CURRENCY_PREFIX[s[0]]
        s = s[1:].strip()
        rules.append("strip_currency")
    if s.endswith("%"):
        unit = "%"
        s = s[:-1].strip()
        rules.append("strip_percent")

    if _PLAIN_NUMBER.match(s):
        if isinstance(raw, str) and not rules:
            rules.append("text_to_number")
        return float(s), unit, "+".join(rules) if rules else "text_to_number"
    if _THOUSAND_GROUP_US.match(s):
        rules.append("strip_thousand_sep")
        return float(s.replace(",", "")), unit, "+".join(rules)
    if _EU_DECIMAL.match(s):
        rules.append("comma_decimal")
        return float(s.replace(",", ".")), unit, "+".join(rules)
    return None


def try_parse_date(raw: Cell) -> tuple[str, str | None] | None:
    """Attempt to parse a date/period into (iso_string, rule_name). Returns None if invalid."""
    if raw is None or isinstance(raw, (bool, int, float)):
        return None
    s = str(raw).strip()
    if s.lower() in _SENTINELS:
        return None
    # Strip ISO datetime time part if present
    if "T" in s and len(s) >= 19:
        try:
            parsed = dt.datetime.fromisoformat(s)
            return parsed.date().isoformat(), "iso_datetime_to_date"
        except ValueError:
            pass
    if m := _QUARTER.match(s):
        out = f"{m.group(1)}-Q{m.group(2)}"
        return out, None if out == str(raw) else "normalize_quarter"
    if m := _YEAR_MONTH.match(s):
        yr, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            out = f"{yr:04d}-{mo:02d}"
            return out, None if out == str(raw) else "normalize_year_month"
    if m := _COMPACT_DATE.match(s):
        try:
            d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return d.isoformat(), "compact_date_to_iso"
        except ValueError:
            return None
    for fmt in _DATE_FORMATS:
        try:
            d = dt.datetime.strptime(s, fmt).date()
            out = d.isoformat()
            rule = None if out == str(raw) else f"date_to_iso({fmt})"
            return out, rule
        except ValueError:
            continue
    return None


def clean_text(
    raw: Cell,
    *,
    uppercase: bool = False,
) -> tuple[str | None, str | None]:
    """Clean a text value. Returns (cleaned, rule_name_if_changed)."""
    if raw is None:
        return None, None
    s = str(raw)
    stripped = _WS.sub(" ", s).strip()
    if stripped.lower() in _SENTINELS:
        return None, "sentinel_to_null" if s != "" else None
    out = stripped.upper() if uppercase else stripped
    if out != s:
        rules = []
        if stripped != s:
            rules.append("trim_whitespace")
        if uppercase and out != stripped:
            rules.append("uppercase_id")
        return out, "+".join(rules) or "normalize_text"
    return out, None


def clean_unit(raw: Cell) -> tuple[str | None, str | None]:
    cleaned, rule = clean_text(raw)
    if cleaned is None:
        return None, rule
    mapped = _UNIT_MAP.get(cleaned.lower(), cleaned)
    if mapped != cleaned:
        return mapped, "normalize_unit"
    return mapped, rule


def record_change(
    changes: list[CleaningChange],
    *,
    import_id: int,
    source_file: str,
    source_table: str,
    source_row: int,
    field: str,
    raw: Cell,
    cleaned: object,
    rule: str | None,
) -> None:
    if not rule:
        return
    changes.append(
        CleaningChange(
            import_id=import_id,
            source_file=source_file,
            source_table=source_table,
            source_row=source_row,
            field=field,
            raw_value=None if raw is None else str(raw),
            cleaned_value=None if cleaned is None else str(cleaned),
            rule=rule,
        )
    )
