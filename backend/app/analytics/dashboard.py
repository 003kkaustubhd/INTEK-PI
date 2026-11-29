"""Pre-aggregated dashboard analytics engine for M5.

All chart payloads (KPI cards, target vs actual, employee rankings, department
comparison, monthly trends, quarterly comparison, department x KPI heatmap,
performance distribution, and employee drill-down) are aggregated in Python so
the frontend never has to download or aggregate raw 50k-row datasets.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from statistics import median
from typing import Any, Iterable

from app.database.models import KpiRecord

_PERIOD_RE = re.compile(r"^(\d{4})-(\d{2})(?:-\d{2})?$")
_QUARTER_RE = re.compile(r"^(\d{4})-Q([1-4])$")

_DIST_BINS: tuple[tuple[str, float | None, float | None], ...] = (
    ("< 60%", None, 60.0),
    ("60–70%", 60.0, 70.0),
    ("70–80%", 70.0, 80.0),
    ("80–90%", 80.0, 90.0),
    ("90–100%", 90.0, 100.0),
    ("100–110%", 100.0, 110.0),
    ("110–120%", 110.0, 120.0),
    ("120%+", 120.0, None),
)


@dataclass(frozen=True)
class DashboardRecord:
    source_file: str
    source_table: str
    source_row: int
    employee_id: str | None
    employee_name: str | None
    canonical_employee_key: str | None
    department: str | None
    period: str | None
    kpi_name: str | None
    target: float | None
    actual: float | None
    unit: str | None
    status: str
    achievement_pct: float | None
    variance: float | None


@dataclass(frozen=True)
class DashboardFilters:
    period: str | None = None
    department: str | None = None
    employee: str | None = None
    kpi_name: str | None = None


def _extract_metric(kv: dict[str, Any], key: str) -> float | None:
    entry = kv.get(key)
    if isinstance(entry, dict) and entry.get("status") == "ok":
        val = entry.get("value")
        if isinstance(val, (int, float)):
            return float(val)
    return None


def records_from_orm(rows: Iterable[KpiRecord]) -> list[DashboardRecord]:
    out: list[DashboardRecord] = []
    for r in rows:
        kv = json.loads(r.kpi_values_json) if r.kpi_values_json else {}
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
                achievement_pct=_extract_metric(kv, "achievement_pct"),
                variance=_extract_metric(kv, "variance"),
            )
        )
    return out


def period_to_month(period: str | None) -> str | None:
    if not period:
        return None
    m = _PERIOD_RE.match(period.strip())
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    return None


def period_to_quarter(period: str | None) -> str | None:
    if not period:
        return None
    p = period.strip()
    qm = _QUARTER_RE.match(p)
    if qm:
        return f"{qm.group(1)}-Q{qm.group(2)}"
    m = _PERIOD_RE.match(p)
    if m:
        year = m.group(1)
        month = int(m.group(2))
        if 1 <= month <= 12:
            q = ((month - 1) // 3) + 1
            return f"{year}-Q{q}"
    return None


def _matches_period(record_period: str | None, filter_period: str) -> bool:
    if not record_period:
        return False
    rp = record_period.strip()
    fp = filter_period.strip()
    if rp == fp:
        return True
    if _QUARTER_RE.match(fp):
        return period_to_quarter(rp) == fp
    if len(fp) == 7 and period_to_month(rp) == fp:
        return True
    return False


def _emp_label(r: DashboardRecord) -> str:
    if r.employee_id and r.employee_name:
        return f"{r.employee_id} · {r.employee_name}"
    return r.employee_name or r.canonical_employee_key or "(Unidentified)"


def _apply_filters(records: list[DashboardRecord], filters: DashboardFilters) -> list[DashboardRecord]:
    out: list[DashboardRecord] = []
    for r in records:
        if filters.period and not _matches_period(r.period, filters.period):
            continue
        if filters.department and (r.department or "(Unassigned)") != filters.department:
            continue
        if filters.employee and (r.canonical_employee_key or "(Unidentified)") != filters.employee:
            continue
        if filters.kpi_name and (r.kpi_name or "(Unnamed KPI)") != filters.kpi_name:
            continue
        out.append(r)
    return out


def _build_filter_options(records: list[DashboardRecord]) -> dict[str, Any]:
    months: set[str] = set()
    quarters: set[str] = set()
    raw_periods: set[str] = set()
    depts: set[str] = set()
    kpis: set[str] = set()
    emps: dict[str, str] = {}

    for r in records:
        if r.period:
            m = period_to_month(r.period)
            if m:
                months.add(m)
            else:
                raw_periods.add(r.period.strip())
            q = period_to_quarter(r.period)
            if q:
                quarters.add(q)
        if r.department:
            depts.add(r.department)
        if r.kpi_name:
            kpis.add(r.kpi_name)
        if r.canonical_employee_key:
            label = _emp_label(r)
            if r.canonical_employee_key not in emps or len(label) > len(emps[r.canonical_employee_key]):
                emps[r.canonical_employee_key] = label

    periods = sorted(months) + sorted(quarters) + sorted(raw_periods)
    return {
        "periods": periods,
        "departments": sorted(depts),
        "employees": [{"key": k, "label": v} for k, v in sorted(emps.items(), key=lambda kv: kv[1].lower())],
        "kpis": sorted(kpis),
    }


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def build_dashboard_data(
    all_records: list[DashboardRecord],
    filters: DashboardFilters | None = None,
    *,
    max_rankings: int = 25,
) -> dict[str, Any]:
    """Compute all pre-aggregated dashboard chart payloads."""
    flt = filters or DashboardFilters()
    options = _build_filter_options(all_records)
    filtered = _apply_filters(all_records, flt)

    valid = flagged = rejected = 0
    total_target = 0.0
    total_actual = 0.0
    total_variance = 0.0
    all_achs: list[float] = []
    hit_count = 0
    emp_keys: set[str] = set()
    dept_keys: set[str] = set()
    kpi_keys: set[str] = set()

    # Aggregation buckets
    kpi_buckets: dict[str, list[Any]] = {}  # kpi -> [target_sum, actual_sum, ach_list]
    emp_buckets: dict[str, list[Any]] = {}  # key -> [label, dept, count, target, actual, ach_list, flagged]
    dept_buckets: dict[str, list[Any]] = {}  # dept -> [emp_set, count, target, actual, var, ach_list, flagged]
    month_buckets: dict[str, list[Any]] = {}  # YYYY-MM -> [count, target, actual, ach_list]
    quarter_buckets: dict[str, list[Any]] = {}  # YYYY-Qn -> [count, target, actual, ach_list]
    heat_buckets: dict[tuple[str, str], list[float]] = defaultdict(list)  # (dept, kpi) -> ach_list
    heat_counts: dict[tuple[str, str], int] = defaultdict(int)

    dist_counts = [0] * len(_DIST_BINS)

    for r in filtered:
        if r.status == "valid":
            valid += 1
        elif r.status == "flagged":
            flagged += 1
        else:
            rejected += 1
            continue  # Rejected rows stay in counts, excluded from numeric chart aggregations

        if r.canonical_employee_key:
            emp_keys.add(r.canonical_employee_key)
        if r.department:
            dept_keys.add(r.department)
        if r.kpi_name:
            kpi_keys.add(r.kpi_name)

        t = r.target or 0.0
        a = r.actual or 0.0
        v = r.variance if r.variance is not None else (a - t if r.target is not None and r.actual is not None else 0.0)
        if r.target is not None:
            total_target += r.target
        if r.actual is not None:
            total_actual += r.actual
        if r.target is not None and r.actual is not None:
            total_variance += v

        ach = r.achievement_pct
        if ach is not None:
            all_achs.append(ach)
            if ach >= 100.0:
                hit_count += 1
            for idx, (_lbl, lo, hi) in enumerate(_DIST_BINS):
                if (lo is None or ach >= lo) and (hi is None or ach < hi):
                    dist_counts[idx] += 1
                    break

        kpi = r.kpi_name or "(Unnamed KPI)"
        kb = kpi_buckets.get(kpi)
        if kb is None:
            kb = [0.0, 0.0, []]
            kpi_buckets[kpi] = kb
        kb[0] += t
        kb[1] += a
        if ach is not None:
            kb[2].append(ach)

        ekey = r.canonical_employee_key or "(Unidentified)"
        eb = emp_buckets.get(ekey)
        if eb is None:
            eb = [_emp_label(r), r.department or "(Unassigned)", 0, 0.0, 0.0, [], 0]
            emp_buckets[ekey] = eb
        else:
            lbl = _emp_label(r)
            if len(lbl) > len(eb[0]):
                eb[0] = lbl
        eb[2] += 1
        eb[3] += t
        eb[4] += a
        if ach is not None:
            eb[5].append(ach)
        if r.status != "valid":
            eb[6] += 1

        dept = r.department or "(Unassigned)"
        db = dept_buckets.get(dept)
        if db is None:
            db = [set(), 0, 0.0, 0.0, 0.0, [], 0]
            dept_buckets[dept] = db
        if r.canonical_employee_key:
            db[0].add(r.canonical_employee_key)
        db[1] += 1
        db[2] += t
        db[3] += a
        db[4] += v
        if ach is not None:
            db[5].append(ach)
        if r.status != "valid":
            db[6] += 1

        m = period_to_month(r.period)
        if m:
            mb = month_buckets.get(m)
            if mb is None:
                mb = [0, 0.0, 0.0, []]
                month_buckets[m] = mb
            mb[0] += 1
            mb[1] += t
            mb[2] += a
            if ach is not None:
                mb[3].append(ach)

        q = period_to_quarter(r.period)
        if q:
            qb = quarter_buckets.get(q)
            if qb is None:
                qb = [0, 0.0, 0.0, []]
                quarter_buckets[q] = qb
            qb[0] += 1
            qb[1] += t
            qb[2] += a
            if ach is not None:
                qb[3].append(ach)

        heat_counts[(dept, kpi)] += 1
        if ach is not None:
            heat_buckets[(dept, kpi)].append(ach)

    # 1. KPI cards
    kpis_card = {
        "total_records": len(filtered),
        "valid_records": valid,
        "flagged_records": flagged,
        "rejected_records": rejected,
        "distinct_employees": len(emp_keys),
        "distinct_departments": len(dept_keys),
        "distinct_kpis": len(kpi_keys),
        "total_target": round(total_target, 2),
        "total_actual": round(total_actual, 2),
        "total_variance": round(total_variance, 2),
        "avg_achievement_pct": _avg(all_achs),
        "median_achievement_pct": round(float(median(all_achs)), 2) if all_achs else None,
        "target_hit_rate_pct": round((hit_count / len(all_achs)) * 100.0, 1) if all_achs else None,
    }

    # 2. Target vs Actual (by KPI)
    sorted_kpis = sorted(kpi_buckets.keys())
    target_vs_actual = {
        "labels": sorted_kpis,
        "targets": [round(kpi_buckets[k][0], 2) for k in sorted_kpis],
        "actuals": [round(kpi_buckets[k][1], 2) for k in sorted_kpis],
        "avg_achievement": [_avg(kpi_buckets[k][2]) for k in sorted_kpis],
    }

    # 3. Employee rankings (descending by avg_achievement_pct, top N)
    ranked_all = [
        {
            "key": k,
            "label": v[0],
            "department": v[1],
            "records": v[2],
            "total_target": round(v[3], 2),
            "total_actual": round(v[4], 2),
            "avg_achievement_pct": _avg(v[5]),
            "flagged": v[6],
        }
        for k, v in emp_buckets.items()
    ]
    ranked_all.sort(
        key=lambda x: (x["avg_achievement_pct"] is not None, x["avg_achievement_pct"] or -1e9, x["label"]),
        reverse=True,
    )
    employee_rankings = {
        "total_employees": len(ranked_all),
        "items": ranked_all[:max_rankings],
    }

    # 4. Department comparison
    dept_items = [
        {
            "department": dept,
            "employees": len(v[0]),
            "records": v[1],
            "total_target": round(v[2], 2),
            "total_actual": round(v[3], 2),
            "total_variance": round(v[4], 2),
            "avg_achievement_pct": _avg(v[5]),
            "flagged": v[6],
        }
        for dept, v in sorted(dept_buckets.items())
    ]

    # 5. Monthly trends
    sorted_months = sorted(month_buckets.keys())
    monthly_trends = {
        "months": sorted_months,
        "records": [month_buckets[m][0] for m in sorted_months],
        "total_target": [round(month_buckets[m][1], 2) for m in sorted_months],
        "total_actual": [round(month_buckets[m][2], 2) for m in sorted_months],
        "avg_achievement": [_avg(month_buckets[m][3]) for m in sorted_months],
    }

    # 6. Quarterly comparison
    sorted_quarters = sorted(quarter_buckets.keys())
    quarterly_comparison = {
        "quarters": sorted_quarters,
        "records": [quarter_buckets[q][0] for q in sorted_quarters],
        "total_target": [round(quarter_buckets[q][1], 2) for q in sorted_quarters],
        "total_actual": [round(quarter_buckets[q][2], 2) for q in sorted_quarters],
        "avg_achievement": [_avg(quarter_buckets[q][3]) for q in sorted_quarters],
    }

    # 7. Heatmap (Department x KPI avg achievement %)
    heat_depts = sorted(dept_buckets.keys())
    heat_kpis = sorted_kpis
    heatmap = {
        "x_labels": heat_kpis,
        "y_labels": heat_depts,
        "z": [[_avg(heat_buckets.get((d, k), [])) for k in heat_kpis] for d in heat_depts],
        "counts": [[heat_counts.get((d, k), 0) for k in heat_kpis] for d in heat_depts],
    }

    # 8. Performance distribution
    performance_distribution = {
        "bin_labels": [b[0] for b in _DIST_BINS],
        "counts": dist_counts,
        "min_val": round(min(all_achs), 2) if all_achs else None,
        "max_val": round(max(all_achs), 2) if all_achs else None,
        "mean_val": _avg(all_achs),
        "median_val": round(float(median(all_achs)), 2) if all_achs else None,
        "total_scored": len(all_achs),
    }

    return {
        "filters": {
            "period": flt.period,
            "department": flt.department,
            "employee": flt.employee,
            "kpi_name": flt.kpi_name,
        },
        "filter_options": options,
        "kpis": kpis_card,
        "target_vs_actual": target_vs_actual,
        "employee_rankings": employee_rankings,
        "department_comparison": dept_items,
        "monthly_trends": monthly_trends,
        "quarterly_comparison": quarterly_comparison,
        "heatmap": heatmap,
        "performance_distribution": performance_distribution,
    }


def build_employee_drilldown(
    all_records: list[DashboardRecord],
    employee_key: str,
    filters: DashboardFilters | None = None,
    *,
    max_records: int = 200,
) -> dict[str, Any] | None:
    """Return pre-aggregated drill-down payload for one employee."""
    base_flt = filters or DashboardFilters()
    scoped = _apply_filters(
        all_records,
        DashboardFilters(
            period=base_flt.period,
            department=base_flt.department,
            employee=employee_key,
            kpi_name=base_flt.kpi_name,
        ),
    )
    if not scoped:
        return None

    emp_id: str | None = None
    emp_name: str | None = None
    dept: str | None = None
    valid = flagged = rejected = 0
    total_target = 0.0
    total_actual = 0.0
    total_variance = 0.0
    achs: list[float] = []

    month_buckets: dict[str, list[Any]] = {}
    kpi_buckets: dict[str, list[Any]] = {}
    rec_rows: list[dict[str, Any]] = []

    for r in scoped:
        if r.employee_id and not emp_id:
            emp_id = r.employee_id
        if r.employee_name and (not emp_name or len(r.employee_name) > len(emp_name)):
            emp_name = r.employee_name
        if r.department and not dept:
            dept = r.department

        if r.status == "valid":
            valid += 1
        elif r.status == "flagged":
            flagged += 1
        else:
            rejected += 1

        if r.status != "rejected":
            t = r.target or 0.0
            a = r.actual or 0.0
            v = r.variance if r.variance is not None else (a - t if r.target is not None and r.actual is not None else 0.0)
            if r.target is not None:
                total_target += r.target
            if r.actual is not None:
                total_actual += r.actual
            if r.target is not None and r.actual is not None:
                total_variance += v
            if r.achievement_pct is not None:
                achs.append(r.achievement_pct)

            m = period_to_month(r.period)
            if m:
                mb = month_buckets.setdefault(m, [0.0, 0.0, []])
                mb[0] += t
                mb[1] += a
                if r.achievement_pct is not None:
                    mb[2].append(r.achievement_pct)

            kpi = r.kpi_name or "(Unnamed KPI)"
            kb = kpi_buckets.setdefault(kpi, [0, 0.0, 0.0, []])
            kb[0] += 1
            kb[1] += t
            kb[2] += a
            if r.achievement_pct is not None:
                kb[3].append(r.achievement_pct)

        if len(rec_rows) < max_records:
            rec_rows.append(
                {
                    "period": r.period,
                    "kpi_name": r.kpi_name,
                    "department": r.department,
                    "target": r.target,
                    "actual": r.actual,
                    "unit": r.unit,
                    "achievement_pct": r.achievement_pct,
                    "variance": r.variance,
                    "status": r.status,
                    "source_file": r.source_file,
                    "source_row": r.source_row,
                }
            )

    sorted_months = sorted(month_buckets.keys())
    return {
        "employee_key": employee_key,
        "employee_id": emp_id,
        "employee_name": emp_name or employee_key,
        "department": dept or "(Unassigned)",
        "summary": {
            "records": len(scoped),
            "valid": valid,
            "flagged": flagged,
            "rejected": rejected,
            "total_target": round(total_target, 2),
            "total_actual": round(total_actual, 2),
            "total_variance": round(total_variance, 2),
            "avg_achievement_pct": _avg(achs),
        },
        "monthly_trend": {
            "months": sorted_months,
            "total_target": [round(month_buckets[m][0], 2) for m in sorted_months],
            "total_actual": [round(month_buckets[m][1], 2) for m in sorted_months],
            "avg_achievement": [_avg(month_buckets[m][2]) for m in sorted_months],
        },
        "by_kpi": [
            {
                "kpi_name": k,
                "records": v[0],
                "total_target": round(v[1], 2),
                "total_actual": round(v[2], 2),
                "avg_achievement_pct": _avg(v[3]),
            }
            for k, v in sorted(kpi_buckets.items())
        ],
        "records": rec_rows,
    }


def dashboard_to_csv_bytes(payload: dict[str, Any], *, utf8_bom: bool = True) -> bytes:
    """Export the currently filtered dashboard summary tables to one clean CSV."""
    buf = io.StringIO()
    w = csv.writer(buf)

    w.writerow(["Section", "Key / Label", "Department", "Records", "Total Target", "Total Actual", "Total Variance", "Avg Achievement %", "Flagged"])
    k = payload["kpis"]
    w.writerow([
        "Overview", "All Filtered Records", "", k["total_records"], k["total_target"],
        k["total_actual"], k["total_variance"], k["avg_achievement_pct"], k["flagged_records"],
    ])
    for d in payload["department_comparison"]:
        w.writerow([
            "Department", d["department"], d["department"], d["records"], d["total_target"],
            d["total_actual"], d["total_variance"], d["avg_achievement_pct"], d["flagged"],
        ])
    for e in payload["employee_rankings"]["items"]:
        w.writerow([
            "Employee", e["label"], e["department"], e["records"], e["total_target"],
            e["total_actual"], round(e["total_actual"] - e["total_target"], 2), e["avg_achievement_pct"], e["flagged"],
        ])
    mt = payload["monthly_trends"]
    for i, m in enumerate(mt["months"]):
        w.writerow([
            "Monthly Trend", m, "", mt["records"][i], mt["total_target"][i],
            mt["total_actual"][i], round(mt["total_actual"][i] - mt["total_target"][i], 2), mt["avg_achievement"][i], "",
        ])
    qc = payload["quarterly_comparison"]
    for i, q in enumerate(qc["quarters"]):
        w.writerow([
            "Quarterly", q, "", qc["records"][i], qc["total_target"][i],
            qc["total_actual"][i], round(qc["total_actual"][i] - qc["total_target"][i], 2), qc["avg_achievement"][i], "",
        ])

    encoding = "utf-8-sig" if utf8_bom else "utf-8"
    return buf.getvalue().encode(encoding)
