"""
Scrape GHCR container image download counts and join with absolute publish dates.

Strategy:
- API (gh CLI, authenticated): version IDs + created_at timestamps + tags
- HTML scrape: version_id -> download count (only available in HTML)
- Join on version_id -> per-package JSON + CSV

Resumable: caches API + per-page HTML parse output. Re-running skips completed pages.

Pacing: 1-3s jitter between HTML requests, longer pause every 50 requests,
exponential backoff on 429/503.
"""
from __future__ import annotations

import csv
import json
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

OWNER = "danny-avila"
PACKAGES = [
    "librechat-dev",
    "librechat",
    "librechat-dev-api",
    "librechat-chart/librechat",
    "librechat-api",
]

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data"
CACHE_DIR = ROOT / "cache"
LOG_FILE = ROOT / "scrape.log"

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:131.0) Gecko/20100101 Firefox/131.0",
]
UA = random.choice(USER_AGENTS)

MIN_DELAY = 1.0
MAX_DELAY = 3.0
LONG_PAUSE_EVERY = 50
LONG_PAUSE_MIN = 6.0
LONG_PAUSE_MAX = 12.0
MAX_RETRIES = 5
REQUEST_TIMEOUT = 30


def log(msg: str) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    line = f"[{stamp}] {msg}"
    print(line, flush=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def slugify(pkg: str) -> str:
    return pkg.replace("/", "__")


def url_pkg(pkg: str) -> str:
    return urllib.parse.quote(pkg, safe="")


def http_get(url: str, attempt: int = 1) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "identity",
            "Cache-Control": "no-cache",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        if e.code in (429, 503) and attempt <= MAX_RETRIES:
            wait = (2 ** attempt) + random.uniform(0, 2)
            log(f"  HTTP {e.code} on attempt {attempt}, sleeping {wait:.1f}s")
            time.sleep(wait)
            return http_get(url, attempt + 1)
        raise
    except (urllib.error.URLError, TimeoutError) as e:
        if attempt <= MAX_RETRIES:
            wait = (2 ** attempt) + random.uniform(0, 2)
            log(f"  Network error {e}, retry {attempt}, sleep {wait:.1f}s")
            time.sleep(wait)
            return http_get(url, attempt + 1)
        raise


def fetch_api_versions(pkg: str) -> list[dict]:
    cache = CACHE_DIR / f"{slugify(pkg)}_api.json"
    if cache.exists():
        log(f"  API: cached {cache.name}")
        return json.loads(cache.read_text(encoding="utf-8"))

    log(f"  API: fetching all versions for {pkg}")
    encoded = url_pkg(pkg)
    result = subprocess.run(
        [
            "gh", "api",
            f"/users/{OWNER}/packages/container/{encoded}/versions",
            "--paginate",
            "--slurp",
        ],
        capture_output=True, text=True, encoding="utf-8",
    )
    if result.returncode != 0:
        log(f"  API ERROR: {result.stderr.strip()}")
        raise RuntimeError(result.stderr)

    pages = json.loads(result.stdout)
    versions: list[dict] = []
    for page in pages:
        versions.extend(page)
    cache.write_text(json.dumps(versions, indent=2), encoding="utf-8")
    log(f"  API: got {len(versions)} versions, cached")
    return versions


TOTAL_PAGES_RE = re.compile(r'data-total-pages="(\d+)"')
ROW_SPLIT_RE = re.compile(r'<li data-view-component="true" class="Box-row">')
DOWNLOAD_RE = re.compile(
    r'>\s*([\d,]+)\s*<span class="sr-only">Version downloads</span>',
)


def version_id_re_for(pkg: str) -> re.Pattern[str]:
    encoded = url_pkg(pkg)
    return re.compile(
        rf'/users/{OWNER}/packages/container/{re.escape(encoded)}/(\d+)'
    )


def parse_html_page(html: str, vid_re: re.Pattern[str]) -> tuple[list[dict], int | None]:
    total = None
    m = TOTAL_PAGES_RE.search(html)
    if m:
        total = int(m.group(1))

    rows: list[dict] = []
    chunks = ROW_SPLIT_RE.split(html)[1:]
    for chunk in chunks:
        vid_match = vid_re.search(chunk)
        dl_match = DOWNLOAD_RE.search(chunk)
        if not vid_match or not dl_match:
            continue
        vid = int(vid_match.group(1))
        downloads = int(dl_match.group(1).replace(",", ""))
        rows.append({"version_id": vid, "downloads": downloads})
    return rows, total


def fetch_html_versions(pkg: str) -> dict[int, int]:
    """Returns version_id -> downloads. Per-page cache; resumable."""
    encoded = url_pkg(pkg)
    page_cache_dir = CACHE_DIR / f"{slugify(pkg)}_html_pages"
    page_cache_dir.mkdir(parents=True, exist_ok=True)

    vid_re = version_id_re_for(pkg)

    page = 1
    total_pages: int | None = None
    all_rows: dict[int, int] = {}
    requests_made = 0

    while True:
        page_file = page_cache_dir / f"page_{page:04d}.json"
        if page_file.exists():
            cached = json.loads(page_file.read_text(encoding="utf-8"))
            for row in cached["rows"]:
                all_rows[row["version_id"]] = row["downloads"]
            if total_pages is None:
                total_pages = cached.get("total_pages")
            log(f"  HTML page {page}/{total_pages or '?'}: cached ({len(cached['rows'])} rows)")
        else:
            url = f"https://github.com/{OWNER}/LibreChat/pkgs/container/{encoded}/versions?page={page}"
            html = http_get(url)
            rows, discovered_total = parse_html_page(html, vid_re)
            if total_pages is None and discovered_total is not None:
                total_pages = discovered_total
            page_file.write_text(
                json.dumps({"page": page, "total_pages": total_pages, "rows": rows}, indent=2),
                encoding="utf-8",
            )
            for row in rows:
                all_rows[row["version_id"]] = row["downloads"]
            log(f"  HTML page {page}/{total_pages or '?'}: fetched ({len(rows)} rows)")
            requests_made += 1
            delay = random.uniform(MIN_DELAY, MAX_DELAY)
            if requests_made % LONG_PAUSE_EVERY == 0:
                delay = random.uniform(LONG_PAUSE_MIN, LONG_PAUSE_MAX)
                log(f"  long pause: sleeping {delay:.1f}s")
            time.sleep(delay)

        if total_pages is None:
            log(f"  WARN: no total_pages discovered; stopping after page {page}")
            break
        if page >= total_pages:
            break
        page += 1

    return all_rows


def combine(pkg: str, api_versions: list[dict], html_dls: dict[int, int]) -> list[dict]:
    combined = []
    for v in api_versions:
        vid = v["id"]
        tags = v.get("metadata", {}).get("container", {}).get("tags", [])
        combined.append({
            "package": pkg,
            "version_id": vid,
            "name": v["name"],
            "tags": tags,
            "created_at": v["created_at"],
            "updated_at": v["updated_at"],
            "downloads": html_dls.get(vid),
        })
    combined.sort(key=lambda r: r["created_at"], reverse=True)
    return combined


def write_outputs(pkg: str, rows: list[dict]) -> None:
    slug = slugify(pkg)
    json_path = DATA_DIR / f"{slug}.json"
    csv_path = DATA_DIR / f"{slug}.csv"

    with json_path.open("w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2, default=str)

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["package", "version_id", "created_at", "updated_at", "downloads", "tags", "name"])
        for r in rows:
            w.writerow([
                r["package"],
                r["version_id"],
                r["created_at"],
                r["updated_at"],
                r["downloads"] if r["downloads"] is not None else "",
                "|".join(r["tags"]),
                r["name"],
            ])
    log(f"  wrote {json_path.name} + {csv_path.name}")


def process_package(pkg: str) -> dict:
    log(f"=== {pkg} ===")
    api_versions = fetch_api_versions(pkg)
    html_dls = fetch_html_versions(pkg)
    combined = combine(pkg, api_versions, html_dls)
    write_outputs(pkg, combined)

    matched = sum(1 for r in combined if r["downloads"] is not None)
    total_dl = sum((r["downloads"] or 0) for r in combined)
    summary = {
        "package": pkg,
        "api_versions": len(api_versions),
        "html_versions": len(html_dls),
        "matched": matched,
        "total_downloads": total_dl,
    }
    log(f"  summary: {json.dumps(summary)}")
    return summary


def main() -> int:
    DATA_DIR.mkdir(exist_ok=True)
    CACHE_DIR.mkdir(exist_ok=True)
    log(f"--- run start (UA={UA[:60]}...) ---")

    targets = PACKAGES
    if len(sys.argv) > 1:
        targets = sys.argv[1:]
        log(f"targeting subset: {targets}")

    summaries = []
    for pkg in targets:
        try:
            summaries.append(process_package(pkg))
        except Exception as e:
            log(f"  FATAL for {pkg}: {e!r}")
            summaries.append({"package": pkg, "error": repr(e)})

    summary_path = DATA_DIR / "_summary.json"
    summary_path.write_text(
        json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(), "packages": summaries}, indent=2),
        encoding="utf-8",
    )
    log("--- run complete ---")
    return 0


if __name__ == "__main__":
    sys.exit(main())
