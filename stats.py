"""Quick aggregate stats across all scraped packages."""
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).parent / "data"
PACKAGES = [
    "librechat-dev", "librechat", "librechat-dev-api",
    "librechat-chart__librechat", "librechat-api",
]

grand_total = 0
print(f"{'package':<28} {'versions':>10} {'downloads':>15} {'first_pub':>12} {'top_version':>15}")
print("-" * 90)

all_versions = []
for slug in PACKAGES:
    rows = json.loads((DATA / f"{slug}.json").read_text(encoding="utf-8"))
    total = sum(r["downloads"] or 0 for r in rows)
    grand_total += total
    first_pub = min(r["created_at"] for r in rows)[:10]
    top = max(rows, key=lambda r: r["downloads"] or 0)
    top_label = (top["tags"][0] if top["tags"] else top["name"][:14]) + f" ({top['downloads']:,})"
    print(f"{slug:<28} {len(rows):>10,} {total:>15,} {first_pub:>12} {top_label:>15}")
    for r in rows:
        all_versions.append(r)

print("-" * 90)
print(f"{'TOTAL':<28} {len(all_versions):>10,} {grand_total:>15,}")

print("\nTop 15 most-downloaded versions across all packages:")
print(f"{'package':<28} {'tags / sha':<50} {'downloads':>12}")
print("-" * 95)
for r in sorted(all_versions, key=lambda x: x["downloads"] or 0, reverse=True)[:15]:
    label = ", ".join(r["tags"]) if r["tags"] else r["name"][:48]
    print(f"{r['package']:<28} {label[:48]:<50} {r['downloads']:>12,}")

by_year_pkg = defaultdict(lambda: defaultdict(int))
for r in all_versions:
    year = r["created_at"][:4]
    by_year_pkg[year][r["package"]] += r["downloads"] or 0

print("\nDownloads by year published (when the image was pushed, not when it was pulled):")
years = sorted(by_year_pkg)
pkgs_sorted = ["librechat-dev", "librechat", "librechat-dev-api", "librechat-api", "librechat-chart/librechat"]
header = f"{'year':>6}  " + "  ".join(f"{p[:18]:>18}" for p in pkgs_sorted) + f"  {'total':>14}"
print(header)
print("-" * len(header))
for y in years:
    row_total = sum(by_year_pkg[y].values())
    cols = "  ".join(f"{by_year_pkg[y][p]:>18,}" for p in pkgs_sorted)
    print(f"{y:>6}  {cols}  {row_total:>14,}")
