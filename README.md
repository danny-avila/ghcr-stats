# ghcr-stats

Scrape and visualize GitHub Container Registry download counts for [LibreChat](https://github.com/danny-avila/LibreChat) container images.

**Live chart:** https://danny-avila.github.io/ghcr-stats/

Tracks the top 5 packages under `ghcr.io/danny-avila/`:

| Package | Purpose |
|---|---|
| `librechat-dev` | Dev builds (per-commit) |
| `librechat` | Release builds |
| `librechat-dev-api` | Dev API-only image |
| `librechat-chart/librechat` | Helm chart OCI artifact |
| `librechat-api` | API-only release image |

## How it works

GitHub does not expose download counts in the packages REST API — only in the HTML version listing. The packages API does, however, give absolute publish timestamps (the HTML only shows relative dates). The scraper combines both:

1. `gh api /users/{owner}/packages/container/{pkg}/versions --paginate` → version IDs + `created_at` ISO timestamps
2. HTML scrape of `/pkgs/container/{pkg}/versions?page=N` → version ID → download count
3. Join on version ID, write `data/{pkg}.json` and `data/{pkg}.csv`

The HTML scraper paces requests with 1–3s jitter, takes a longer pause every 50 requests, and retries on 429/503 with exponential backoff. Per-page results are cached so re-runs only fetch new pages.

## Files

- `scrape.py` — fetch versions + downloads (resumable, cached)
- `chart.py` — generate the self-contained `index.html` chart
- `stats.py` — print aggregate stats to stdout
- `data/{pkg}.json` + `.csv` — per-package version data
- `data/_summary.json` — totals across packages
- `index.html` — self-contained Plotly chart (served by GitHub Pages)

## Important caveat

Downloads are attributed to the **publish date of the version**, not the date pulls happened. GitHub only exposes a cumulative download counter per version, not per-pull timestamps. So "downloads in 2024" here means "downloads to versions pushed in 2024" — those versions kept accruing pulls in 2025/2026 too, and that's all included in their 2024 X-axis position.

True download-over-time series requires snapshotting these counts periodically and diffing.

## Regenerate locally

```bash
python scrape.py    # refresh data (resumes from cache, only fetches new pages)
python chart.py     # rebuild index.html
python stats.py     # print summary
```

Requires Python 3.10+ and `gh` CLI authenticated against your GitHub account.
