"""
Generate a single self-contained interactive HTML chart from the scraped data.

Four views:
  1. Cumulative downloads over time (line per package, attributed to publish date)
  2. Downloads per version (scatter, log-y, hover shows tags + sha)
  3. Release cadence (versions published per month, stacked bar)
  4. Download velocity (downloads / day-of-life since publish)
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent
DATA = ROOT / "data"
OUT = ROOT / "index.html"

PACKAGES = [
    ("librechat-dev", "librechat-dev"),
    ("librechat", "librechat"),
    ("librechat-dev-api", "librechat-dev-api"),
    ("librechat-chart__librechat", "librechat-chart/librechat"),
    ("librechat-api", "librechat-api"),
]

COLORS = {
    "librechat-dev":              "#d62728",
    "librechat":                  "#1f77b4",
    "librechat-dev-api":          "#ff7f0e",
    "librechat-chart/librechat":  "#2ca02c",
    "librechat-api":              "#9467bd",
}


def load_all() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for slug, label in PACKAGES:
        rows = json.loads((DATA / f"{slug}.json").read_text(encoding="utf-8"))
        for r in rows:
            r["downloads"] = r["downloads"] or 0
        out[label] = rows
    return out


def cumulative_traces(packages: dict[str, list[dict]]) -> list[dict]:
    traces = []
    for label, rows in packages.items():
        sorted_rows = sorted(rows, key=lambda r: r["created_at"])
        xs: list[str] = []
        ys: list[int] = []
        running = 0
        for r in sorted_rows:
            running += r["downloads"]
            xs.append(r["created_at"])
            ys.append(running)
        traces.append({
            "type": "scattergl",
            "mode": "lines",
            "name": label,
            "x": xs,
            "y": ys,
            "line": {"color": COLORS[label], "width": 2},
            "hovertemplate": (
                f"<b>{label}</b><br>"
                "%{x|%Y-%m-%d}<br>"
                "Cumulative: %{y:,}<extra></extra>"
            ),
        })
    return traces


def scatter_traces(packages: dict[str, list[dict]]) -> list[dict]:
    traces = []
    for label, rows in packages.items():
        xs = [r["created_at"] for r in rows]
        ys = [max(1, r["downloads"]) for r in rows]
        text = []
        for r in rows:
            tag_str = ", ".join(r["tags"]) if r["tags"] else "(untagged)"
            text.append(f"{tag_str}<br>{r['name'][:32]}<br>{r['downloads']:,} downloads")
        traces.append({
            "type": "scattergl",
            "mode": "markers",
            "name": label,
            "x": xs,
            "y": ys,
            "text": text,
            "marker": {"color": COLORS[label], "size": 5, "opacity": 0.6},
            "hovertemplate": f"<b>{label}</b><br>%{{x|%Y-%m-%d}}<br>%{{text}}<extra></extra>",
        })
    return traces


def cadence_traces(packages: dict[str, list[dict]]) -> list[dict]:
    months_by_pkg: dict[str, dict[str, int]] = {}
    all_months: set[str] = set()
    for label, rows in packages.items():
        counts: dict[str, int] = defaultdict(int)
        for r in rows:
            ym = r["created_at"][:7]
            counts[ym] += 1
            all_months.add(ym)
        months_by_pkg[label] = counts

    sorted_months = sorted(all_months)
    traces = []
    for label, counts in months_by_pkg.items():
        ys = [counts.get(m, 0) for m in sorted_months]
        traces.append({
            "type": "bar",
            "name": label,
            "x": sorted_months,
            "y": ys,
            "marker": {"color": COLORS[label]},
            "hovertemplate": f"<b>{label}</b><br>%{{x}}<br>%{{y}} versions<extra></extra>",
        })
    return traces


def velocity_traces(packages: dict[str, list[dict]]) -> list[dict]:
    today = datetime.now(timezone.utc).date()
    traces = []
    for label, rows in packages.items():
        xs: list[str] = []
        ys: list[float] = []
        text: list[str] = []
        for r in rows:
            created = datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")).date()
            age_days = max(1, (today - created).days)
            velocity = r["downloads"] / age_days
            if velocity < 0.01:
                continue
            xs.append(r["created_at"])
            ys.append(velocity)
            tag_str = ", ".join(r["tags"]) if r["tags"] else "(untagged)"
            text.append(f"{tag_str}<br>{r['downloads']:,} dl / {age_days}d = {velocity:,.1f}/day")
        traces.append({
            "type": "scattergl",
            "mode": "markers",
            "name": label,
            "x": xs,
            "y": ys,
            "text": text,
            "marker": {"color": COLORS[label], "size": 5, "opacity": 0.6},
            "hovertemplate": f"<b>{label}</b><br>%{{x|%Y-%m-%d}}<br>%{{text}}<extra></extra>",
        })
    return traces


HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>LibreChat GHCR download history</title>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js" charset="utf-8"></script>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
         margin: 0; padding: 24px; background: #fafbfc; color: #24292f; }}
  h1 {{ margin: 0 0 8px; font-size: 22px; }}
  .meta {{ color: #57606a; font-size: 13px; margin-bottom: 24px; }}
  .meta code {{ background: #f1f1f1; padding: 1px 5px; border-radius: 4px; font-size: 12px; }}
  .chart-card {{ background: #fff; border: 1px solid #d0d7de; border-radius: 8px;
                 padding: 16px 20px 8px; margin-bottom: 20px; box-shadow: 0 1px 0 rgba(31,35,40,.04); }}
  .chart-card h2 {{ margin: 0 0 4px; font-size: 16px; }}
  .chart-card .desc {{ color: #57606a; font-size: 12px; margin-bottom: 12px; }}
  .chart {{ width: 100%; height: 460px; }}
  .totals {{ display: flex; gap: 16px; flex-wrap: wrap; margin-bottom: 24px; }}
  .totals .stat {{ background: #fff; border: 1px solid #d0d7de; border-radius: 8px;
                   padding: 10px 14px; font-size: 13px; min-width: 180px; }}
  .totals .stat .v {{ font-size: 18px; font-weight: 600; display: block; }}
  .totals .stat .dot {{ display: inline-block; width: 10px; height: 10px; border-radius: 50%;
                        margin-right: 6px; vertical-align: middle; }}
  footer {{ color: #57606a; font-size: 12px; margin-top: 24px; }}
</style>
</head>
<body>
  <h1>LibreChat GHCR download history</h1>
  <div class="meta">
    Scraped {generated}. Downloads attributed to the date each version was <em>pushed</em>,
    not the date pulls actually happened (GitHub does not expose per-pull timestamps).
    Across {total_versions:,} versions, {total_downloads:,} total downloads.
  </div>

  <div class="totals">
    {totals_html}
  </div>

  <div class="chart-card">
    <h2>Cumulative downloads over time</h2>
    <div class="desc">Running sum of lifetime downloads, ordered by version publish date.
      A 2023 version still gains downloads in 2026 — this is "cumulative under the curve up to date X."</div>
    <div id="chart-cum" class="chart"></div>
  </div>

  <div class="chart-card">
    <h2>Downloads per version</h2>
    <div class="desc">One dot per version. X = publish date, Y = lifetime download count (log scale).
      Hover for tag + sha. The spread shows which releases stuck around.</div>
    <div id="chart-scatter" class="chart"></div>
  </div>

  <div class="chart-card">
    <h2>Release cadence (versions per month)</h2>
    <div class="desc">How many versions were pushed each month, stacked by package.</div>
    <div id="chart-cadence" class="chart"></div>
  </div>

  <div class="chart-card">
    <h2>Download velocity (downloads &divide; days since publish)</h2>
    <div class="desc">Less biased toward old versions. Roughly: how fast each version accrued downloads
      across its lifetime. Recent versions with high velocity = current pull traffic.</div>
    <div id="chart-velocity" class="chart"></div>
  </div>

  <footer>Source: <code>ghcr.io/danny-avila/*</code>. Counts from GitHub Packages HTML;
    timestamps from GitHub Packages API. Self-contained: this file embeds all data.</footer>

<script>
const cumTraces = {cum};
const scatterTraces = {scatter};
const cadenceTraces = {cadence};
const velocityTraces = {velocity};

const baseLayout = {{
  margin: {{l: 60, r: 20, t: 20, b: 50}},
  hovermode: "closest",
  legend: {{orientation: "h", y: -0.18}},
  paper_bgcolor: "#fff",
  plot_bgcolor: "#fff",
}};
const config = {{displaylogo: false, responsive: true}};

Plotly.newPlot("chart-cum", cumTraces,
  {{...baseLayout, yaxis: {{title: "Cumulative downloads", tickformat: ",d"}}, xaxis: {{title: "Version publish date"}}}}, config);

Plotly.newPlot("chart-scatter", scatterTraces,
  {{...baseLayout, yaxis: {{title: "Lifetime downloads (log)", type: "log"}}, xaxis: {{title: "Version publish date"}}}}, config);

Plotly.newPlot("chart-cadence", cadenceTraces,
  {{...baseLayout, barmode: "stack", yaxis: {{title: "Versions published"}}, xaxis: {{title: "Month"}}}}, config);

Plotly.newPlot("chart-velocity", velocityTraces,
  {{...baseLayout, yaxis: {{title: "Downloads per day (log)", type: "log"}}, xaxis: {{title: "Version publish date"}}}}, config);
</script>
</body>
</html>
"""


def main() -> None:
    packages = load_all()

    total_versions = sum(len(rows) for rows in packages.values())
    total_downloads = sum(r["downloads"] for rows in packages.values() for r in rows)
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    totals_parts = []
    for label, rows in packages.items():
        n = len(rows)
        dl = sum(r["downloads"] for r in rows)
        totals_parts.append(
            f'<div class="stat"><span class="dot" style="background:{COLORS[label]}"></span>'
            f'<strong>{label}</strong><br>'
            f'<span class="v">{dl:,}</span>{n:,} versions</div>'
        )

    html = HTML_TEMPLATE.format(
        generated=generated,
        total_versions=total_versions,
        total_downloads=total_downloads,
        totals_html="\n    ".join(totals_parts),
        cum=json.dumps(cumulative_traces(packages)),
        scatter=json.dumps(scatter_traces(packages)),
        cadence=json.dumps(cadence_traces(packages)),
        velocity=json.dumps(velocity_traces(packages)),
    )
    OUT.write_text(html, encoding="utf-8")
    size_kb = OUT.stat().st_size / 1024
    print(f"wrote {OUT}  ({size_kb:.0f} KB)")


if __name__ == "__main__":
    main()
