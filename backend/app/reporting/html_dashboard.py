"""Standalone, 100% offline interactive HTML dashboard exporter (M5).

Embeds the local minimal Plotly cartesian bundle and pre-aggregated JSON payload
directly into one self-contained HTML file with zero external URLs or CDN links.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import Any


def _find_plotly_bundle() -> Path:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "resources" / "templates" / "plotly-cartesian.min.js")
    repo_root = Path(__file__).resolve().parents[3]
    candidates.extend(
        [
            repo_root / "resources" / "templates" / "plotly-cartesian.min.js",
            repo_root / "frontend" / "node_modules" / "plotly.js-cartesian-dist-min" / "plotly-cartesian.min.js",
        ]
    )
    for p in candidates:
        if p.is_file():
            return p
    raise FileNotFoundError(
        "Local plotly-cartesian.min.js bundle not found in resources/templates/ or frontend/node_modules/."
    )


def _safe_json_for_script(obj: Any) -> str:
    """Serialize JSON safely for inline <script> embedding (escapes </script> sequences)."""
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def generate_standalone_html_dashboard(
    payload: dict[str, Any],
    output_path: Path,
    *,
    title: str = "INTEK-PI — Interactive Dashboard",
    initial_theme: str = "light",
) -> Path:
    """Write a self-contained offline interactive HTML dashboard to output_path."""
    plotly_js = _find_plotly_bundle().read_text(encoding="utf-8").replace("https://cdn.plot.ly/un/", "")
    # Guard against literal </script> inside minified JS comments/strings.
    plotly_js_safe = plotly_js.replace("</script>", "<\\/script>")
    data_json = _safe_json_for_script(payload)
    safe_title = html.escape(title)
    dark_init = "true" if initial_theme == "dark" else "false"

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{safe_title}</title>
<style>
  :root {{
    --bg: #f8fafc; --card: #ffffff; --border: #e2e8f0; --fg: #0f172a; --muted: #64748b;
    --accent: #2563eb; --good: #16a34a; --warn: #d97706; --bad: #dc2626;
  }}
  body.dark {{
    --bg: #0b1120; --card: #111827; --border: #1e293b; --fg: #f8fafc; --muted: #94a3b8;
    --accent: #60a5fa; --good: #4ade80; --warn: #fbbf24; --bad: #f87171;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg); color: var(--fg); line-height: 1.45;
  }}
  .wrap {{ max-width: 1360px; margin: 0 auto; padding: 24px; }}
  header {{
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 12px; margin-bottom: 20px; padding-bottom: 14px; border-bottom: 1px solid var(--border);
  }}
  h1 {{ margin: 0; font-size: 20px; font-weight: 700; }}
  .subtitle {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
  .btn {{
    padding: 7px 12px; font-size: 12px; font-weight: 500; border-radius: 6px;
    border: 1px solid var(--border); background: var(--card); color: var(--fg); cursor: pointer;
  }}
  .btn:hover {{ border-color: var(--accent); }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 12px; margin-bottom: 18px; }}
  .card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px;
  }}
  .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }}
  .kpi-val {{ font-size: 22px; font-weight: 700; margin-top: 4px; font-variant-numeric: tabular-nums; }}
  .kpi-sub {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}
  .grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }}
  @media (max-width: 960px) {{ .grid {{ grid-template-columns: 1fr; }} }}
  .chart-title {{ font-size: 13px; font-weight: 600; margin: 0 0 8px 0; }}
  .chart-box {{ width: 100%; height: 320px; }}
  .span-2 {{ grid-column: span 2; }}
  @media (max-width: 960px) {{ .span-2 {{ grid-column: span 1; }} }}
  footer {{ margin-top: 24px; font-size: 11px; color: var(--muted); text-align: center; }}
</style>
<script>{plotly_js_safe}</script>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>{safe_title}</h1>
      <div class="subtitle" id="filter-summary">Offline Interactive KPI Report · Zero external network dependencies</div>
    </div>
    <button class="btn" id="theme-toggle" type="button">Toggle Light / Dark</button>
  </header>

  <section class="kpis" id="kpi-cards"></section>

  <section class="grid">
    <div class="card"><h2 class="chart-title">Target vs Actual by KPI</h2><div class="chart-box" id="c-tva"></div></div>
    <div class="card"><h2 class="chart-title">Department Comparison</h2><div class="chart-box" id="c-dept"></div></div>
    <div class="card"><h2 class="chart-title">Monthly Trends</h2><div class="chart-box" id="c-month"></div></div>
    <div class="card"><h2 class="chart-title">Quarterly Comparison</h2><div class="chart-box" id="c-quarter"></div></div>
    <div class="card"><h2 class="chart-title">Employee Rankings (Top 25)</h2><div class="chart-box" id="c-emp"></div></div>
    <div class="card"><h2 class="chart-title">Performance Distribution</h2><div class="chart-box" id="c-dist"></div></div>
    <div class="card span-2"><h2 class="chart-title">Department × KPI Achievement Heatmap (%)</h2><div class="chart-box" id="c-heat"></div></div>
  </section>

  <footer>Generated by INTEK-PI · Self-contained offline HTML report</footer>
</div>

<script>
const DATA = {data_json};
let isDark = {dark_init};

function fmtNum(v, suffix = "") {{
  if (v === null || v === undefined) return "—";
  return Number(v).toLocaleString(undefined, {{ maximumFractionDigits: 2 }}) + suffix;
}}

function renderCards() {{
  const k = DATA.kpis;
  const flt = DATA.filters || {{}};
  const active = Object.entries(flt).filter(([, v]) => v).map(([k, v]) => `${{k}}: ${{v}}`);
  document.getElementById("filter-summary").textContent =
    (active.length ? `Filters: ${{active.join(" · ")}} · ` : "All processed data · ") +
    "Self-contained offline interactive report";

  const cards = [
    ["Avg Achievement", fmtNum(k.avg_achievement_pct, "%"), `Median: ${{fmtNum(k.median_achievement_pct, "%")}}`],
    ["Target Hit Rate", fmtNum(k.target_hit_rate_pct, "%"), `>= 100% achievement`],
    ["Total Actual", fmtNum(k.total_actual), `Target: ${{fmtNum(k.total_target)}}`],
    ["Total Variance", fmtNum(k.total_variance), `${{k.valid_records}} valid · ${{k.flagged_records}} flagged`],
    ["Employees", fmtNum(k.distinct_employees), `${{k.distinct_departments}} departments · ${{k.distinct_kpis}} KPIs`],
  ];
  document.getElementById("kpi-cards").innerHTML = cards.map(([l, v, s]) =>
    `<div class="card"><div class="kpi-label">${{l}}</div><div class="kpi-val">${{v}}</div><div class="kpi-sub">${{s}}</div></div>`
  ).join("");
}}

function baseLayout(extra = {{}}) {{
  const fg = isDark ? "#e2e8f0" : "#0f172a";
  const grid = isDark ? "#1e293b" : "#e2e8f0";
  return Object.assign({{
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    font: {{ color: fg, size: 11 }},
    margin: {{ t: 16, r: 18, b: 44, l: 52 }},
    xaxis: {{ gridcolor: grid, zerolinecolor: grid }},
    yaxis: {{ gridcolor: grid, zerolinecolor: grid }},
    legend: {{ orientation: "h", y: 1.12 }},
  }}, extra);
}}

const CFG = {{ responsive: true, displaylogo: false }};

function renderCharts() {{
  document.body.classList.toggle("dark", isDark);
  const tva = DATA.target_vs_actual;
  Plotly.react("c-tva", [
    {{ type: "bar", name: "Target", x: tva.labels, y: tva.targets, marker: {{ color: "#94a3b8" }} }},
    {{ type: "bar", name: "Actual", x: tva.labels, y: tva.actuals, marker: {{ color: "#2563eb" }} }},
  ], baseLayout({{ barmode: "group" }}), CFG);

  const depts = DATA.department_comparison;
  Plotly.react("c-dept", [
    {{
      type: "bar", name: "Avg Achievement %",
      x: depts.map(d => d.department),
      y: depts.map(d => d.avg_achievement_pct),
      marker: {{ color: depts.map(d => (d.avg_achievement_pct ?? 0) >= 100 ? "#16a34a" : (d.avg_achievement_pct ?? 0) >= 80 ? "#d97706" : "#dc2626") }},
    }},
  ], baseLayout({{ yaxis: {{ title: "%", gridcolor: isDark ? "#1e293b" : "#e2e8f0" }} }}), CFG);

  const mt = DATA.monthly_trends;
  Plotly.react("c-month", [
    {{ type: "scatter", mode: "lines+markers", name: "Avg Achievement %", x: mt.months, y: mt.avg_achievement, line: {{ color: "#2563eb", width: 2.5 }} }},
  ], baseLayout({{ yaxis: {{ title: "%", gridcolor: isDark ? "#1e293b" : "#e2e8f0" }} }}), CFG);

  const qc = DATA.quarterly_comparison;
  Plotly.react("c-quarter", [
    {{ type: "bar", name: "Target", x: qc.quarters, y: qc.total_target, marker: {{ color: "#94a3b8" }} }},
    {{ type: "bar", name: "Actual", x: qc.quarters, y: qc.total_actual, marker: {{ color: "#0ea5e9" }} }},
  ], baseLayout({{ barmode: "group" }}), CFG);

  const emps = [...DATA.employee_rankings.items].reverse();
  Plotly.react("c-emp", [
    {{
      type: "bar", orientation: "h", name: "Avg Achievement %",
      y: emps.map(e => e.label), x: emps.map(e => e.avg_achievement_pct),
      marker: {{ color: "#6366f1" }},
    }},
  ], baseLayout({{ margin: {{ t: 10, r: 18, b: 36, l: 150 }} }}), CFG);

  const dist = DATA.performance_distribution;
  Plotly.react("c-dist", [
    {{ type: "bar", name: "Records", x: dist.bin_labels, y: dist.counts, marker: {{ color: "#8b5cf6" }} }},
  ], baseLayout({{ yaxis: {{ title: "Records", gridcolor: isDark ? "#1e293b" : "#e2e8f0" }} }}), CFG);

  const hm = DATA.heatmap;
  Plotly.react("c-heat", [
    {{
      type: "heatmap", x: hm.x_labels, y: hm.y_labels, z: hm.z,
      colorscale: [[0, "#dc2626"], [0.5, "#f59e0b"], [1, "#16a34a"]],
      zmin: 60, zmax: 120, hoverongaps: false,
    }},
  ], baseLayout({{ margin: {{ t: 16, r: 24, b: 60, l: 120 }} }}), CFG);
}}

document.getElementById("theme-toggle").addEventListener("click", () => {{
  isDark = !isDark;
  renderCharts();
}});
renderCards();
renderCharts();
</script>
</body>
</html>
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(doc, encoding="utf-8")
    return output_path
