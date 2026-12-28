# SERP Checker

A Python CLI for checking where a domain first appears in organic search results by keyword and market. One lookup can cover several target domains. SQLite keeps completed work across restarts.

## Try it offline

Use Python 3.11 or newer. Installation may fetch build tools. The installed demo uses only the standard library, bundled HTML and synthetic data. It needs no browser, network, proxy or API key.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
serp-checker --run-id demo init --demo
serp-checker --run-id demo run --limit 1
serp-checker --run-id demo status
# {"run_id": "demo", "counts": {"done": 1, "pending": 1}}
serp-checker --run-id demo run
serp-checker --run-id demo status
# {"run_id": "demo", "counts": {"done": 2}}
serp-checker --run-id demo export --out demo.csv
```

The first run stops at a task boundary. Ctrl+C also preserves committed tasks. Repeat the same run command to resume. Four input rows yield two searches and three distinct targets. For “lunar pencils”, the second result is shop.orbit.example, so orbit.example ranks 2. The absent domain has a blank rank.

Global options precede the command. The defaults are `--db serp.db` and the current ISO week for `--run-id`. Set an explicit ID to resume across weeks. Export creates a new UTF-8 CSV with a BOM and refuses to overwrite files. Check task_status before interpreting a blank position. Only done means the search completed.

## Your own inputs

Import UTF-8 comma, semicolon or tab separated files. For XLSX or XLSM install `python -m pip install '.[excel]'`. The active sheet must have a header and cached values for formulas.

| Table | Required headers | Optional headers |
| --- | --- | --- |
| Keywords | keyword, domain, geo | |
| Markets | geo, locale, tz | hl, gl, proxy_country |

See [keywords](serpcheck/demo/keywords.csv) and [markets](serpcheck/demo/geos.csv). Use unique market codes, browser locales and IANA time zones. Language defaults to the locale prefix. Region and proxy country default to the market code. Market definitions are shared within a database. Use a separate database when changing them.

## Optional browser checks

Use only where automated access is permitted. Review the provider's terms and applicable restrictions first.

```sh
python -m pip install '.[live,excel]'
python -m playwright install chromium
serp-checker --db checks.db --run-id sample init --keywords words.xlsx --geos markets.csv
serp-checker --db checks.db --run-id sample run --live --top 10 --pages 2
serp-checker --db checks.db --run-id sample status
serp-checker --db checks.db --run-id sample export --out ranks.csv
```

Live mode requires explicit opt-in and runs serially. The optional PROXY_TEMPLATE environment variable accepts a fixed HTTP proxy URL with an optional {country} placeholder. Keep credentials outside the repository. Session rotation and automatic consent clicks are disabled. Recognized access challenges stop the batch. Investigate before explicitly retrying errors with `run --live --retry-errors`. Transient timeouts and server failures get up to two retries by default. Use `run --help` for ranges. The default attempt budget is 45 seconds including pagination, with a five-second delay between live requests.

## Design and limits

- **cli.py and config.py** validate command options and select a run. Status goes to stdout and JSON events go to stderr.
- **runner.py** uses asyncio TaskGroup, bounded workers and per-attempt deadlines. Mock mode supports up to eight workers. Run one process per database at a time.
- **providers.py** implements a common async search interface for fixtures and optional Playwright Chromium. Google markup, localization and consent screens can change. Region hints do not guarantee a physical location.
- **data.py** parses title links inside result fragments, unwraps common redirects and ranks unique URLs in encounter order. DNS names use IDNA and ignore a leading www. Subdomains match on label boundaries. Ads, special widgets and personalized layouts can affect accuracy.
- **storage.py** imports atomically and commits results together with each task state. Keys combine run ID, whitespace-normalized case-sensitive keyword and market. Adding a target requeues that group. New snapshots or changed search depths need a new run ID. Tables and queued work should fit in memory.

## Development

```sh
python -m pip install '.[dev]'
ruff check .
ruff format --check .
python -m pytest -q
```

GitHub Actions checks Python 3.11–3.13 and exercises the installed CLI offline. Tests cover normalization, parsing, workbook import, rollback, cancellation, deduplication, retries, access restrictions and CSV export.
