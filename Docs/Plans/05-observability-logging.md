# Plan 05 — Observability & structured logging (end-to-end step tracking)

**Status:** 🟢 Done · **Belongs to:** cross-cutting (all phases) · Scope agreed with owner.

## Completion notes

Implemented as specced. Verified live against the real search-to-hydration
pipeline: a full run of `scripts/search_and_hydrate.py` against a real YouTube
URL showed the complete ordered trace on the terminal —
`youtube.oembed.ok` → `signals.built` → `query.battery.built` ×3 →
`serp.search.start/ok` ×5 → `candidates.found` → `candidates.deduped` →
`hydrate.start`/`hydrate.oembed.ok`/`scrape.fetch.*`/`hydrate.result` per
candidate — every line tagged with the same `run_id`, matching in
`logs/cdf.log` (JSON) with only warnings/errors mirrored into
`logs/cdf.errors.log`.

One real bug found and fixed during that same verification run, not
hypothetical:

- **The Crawlee stat-table spam (the boxed "Current/Final request
  statistics" tables) was NOT actually being quieted**, despite
  `LOG_THIRD_PARTY_LEVEL=WARNING` flooring the `"crawlee"` logger. Root cause:
  Crawlee's crawler classes explicitly create their logger as
  `logging.getLogger(self.__class__.__name__)` (e.g. `"ParselCrawler"`,
  `"PlaywrightCrawler"`) — a name that has no parent/child relationship with
  `"crawlee"` in Python's dot-hierarchy logger namespace, so setting the level
  on `"crawlee"` alone never touched it. Confirmed by grepping crawlee's
  source (`_abstract_http_crawler.py`) directly rather than guessing. Fixed by
  explicitly listing every crawler class name in the third-party quiet list.
  Re-verified: a fresh terminal run showed zero stat tables, only our own
  structured events.

## Context

Right now the service prints raw Crawlee stats tables and ad-hoc `print()`s, with
no consistent way to watch what the pipeline is doing or to debug a failure.
The owner wants: **when you run the project, you see every step it takes** — from
taking the YouTube URL → extracting its info → building search queries →
searching the browser/SearXNG → each result → scraping/hydrating each candidate
→ downloading videos via yt-dlp → storing them — **and every failure** — printed
readably on the **terminal** AND written to **proper rotating log files**, all
**controlled from the `.env` file**.

We already scaffolded `app/infra/logging.py` (structlog + a PII-scrub processor)
but it is not wired to anything and nothing calls it. This plan makes it real
and instruments every pipeline stage with a consistent event vocabulary, so one
run can be traced end-to-end by a single `run_id`.

### Decisions
- **structlog** (already a dependency) over plain `logging` — gives structured
  key/value events that render as readable text on the terminal and as JSON in
  files, from the same log call.
- **Dual output, always:** a colored human console handler (stderr) **and** a
  rotating JSON file handler — every event goes to both.
- **`.env`-controlled:** level, console-vs-json, file on/off, log dir, rotation
  size/count.
- **`run_id` correlation:** each run/job binds a short id via
  `structlog.contextvars`, so every line it produces carries `run_id=...` and you
  can grep one URL's whole journey.
- **Third-party noise quieted by default** (Crawlee/httpx/boto3/yt_dlp) unless
  `LOG_LEVEL=DEBUG`.

---

## Step 1 — Config (`app/config.py` + `.env.example`)
```python
# --- Logging / observability (Docs/Plans/05-observability-logging.md) ---
log_level: str = "INFO"            # DEBUG|INFO|WARNING|ERROR
log_format: str = "console"        # console (pretty, for terminal) | json
log_to_file: bool = True
log_dir: str = "logs"
log_file_max_bytes: int = 10 * 1024 * 1024   # 10 MB per file
log_file_backups: int = 5                     # keep 5 rotations
log_third_party_level: str = "WARNING"        # crawlee/httpx/boto3/yt_dlp floor unless DEBUG
```
`.env.example` group:
```
LOG_LEVEL=INFO
LOG_FORMAT=console        # switch to "json" for machine-readable terminal output
LOG_TO_FILE=true
LOG_DIR=logs
LOG_FILE_MAX_BYTES=10485760
LOG_FILE_BACKUPS=5
LOG_THIRD_PARTY_LEVEL=WARNING
```
Add `logs/` to `.gitignore`.

## Step 2 — Rewrite `app/infra/logging.py` (the framework)
Full structlog + stdlib integration so one event fans out to a colored console
handler and a rotating JSON file handler, with a shared processor chain, PII
scrubbing, and `run_id` from contextvars.
```python
"""structlog + stdlib logging: readable console + rotating JSON files, one call
fans out to both. Env-controlled (Docs/Plans/05-observability-logging.md).
Public API: configure_logging(), get_logger(), bind_run(), clear_run()."""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys

import structlog
from structlog.contextvars import bind_contextvars, clear_contextvars, merge_contextvars

from app.config import settings

_PII_KEYS = {"email", "phone", "api_key", "access_token", "password", "cookie", "authorization"}
_configured = False


def _scrub_pii(logger: object, method: str, event_dict: dict) -> dict:
    for k in list(event_dict):
        if k.lower() in _PII_KEYS:
            event_dict[k] = "***"
    return event_dict


def configure_logging() -> None:
    """Idempotent. Call once per process at startup (entrypoints in Step 3)."""
    global _configured
    if _configured:
        return

    shared = [
        merge_contextvars,                       # injects run_id etc.
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        _scrub_pii,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,     # renders exc_info=True nicely
    ]
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    console = structlog.stdlib.ProcessorFormatter(
        processor=structlog.dev.ConsoleRenderer(colors=True), foreign_pre_chain=shared,
    )
    as_json = structlog.stdlib.ProcessorFormatter(
        processor=structlog.processors.JSONRenderer(), foreign_pre_chain=shared,
    )
    terminal_fmt = console if settings.log_format == "console" else as_json

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(settings.log_level.upper())

    sh = logging.StreamHandler(sys.stderr)      # terminal
    sh.setFormatter(terminal_fmt)
    root.addHandler(sh)

    if settings.log_to_file:
        os.makedirs(settings.log_dir, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            os.path.join(settings.log_dir, "cdf.log"),
            maxBytes=settings.log_file_max_bytes, backupCount=settings.log_file_backups,
        )
        fh.setFormatter(as_json)                 # files are always JSON
        root.addHandler(fh)

        efh = logging.handlers.RotatingFileHandler(
            os.path.join(settings.log_dir, "cdf.errors.log"),
            maxBytes=settings.log_file_max_bytes, backupCount=settings.log_file_backups,
        )
        efh.setLevel(logging.WARNING)            # failures-only file
        efh.setFormatter(as_json)
        root.addHandler(efh)

    tp = settings.log_third_party_level.upper() if settings.log_level.upper() != "DEBUG" else "INFO"
    for name in ("crawlee", "httpx", "httpcore", "boto3", "botocore",
                 "urllib3", "asyncio", "yt_dlp", "playwright"):
        logging.getLogger(name).setLevel(tp)

    _configured = True


def get_logger(*args: object, **kw: object) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(*args, **kw)


def bind_run(run_id: str, **kw: object) -> None:
    """Start a correlated run — every subsequent log line carries run_id (+kw)."""
    clear_contextvars()
    bind_contextvars(run_id=run_id, **kw)


def clear_run() -> None:
    clear_contextvars()
```

## Step 3 — Wire `configure_logging()` at every entrypoint
- `app/main.py` (api) — call at import/startup, before creating the FastAPI app.
- `app/workers/main.py` and `app/workers/media.py` — call in `on_startup`; bind a `run_id` per job at the top of each task (`bind_run(f"job:{job_id}")`).
- **Every `scripts/*.py`** (`hydrate_url.py`, `search_and_hydrate.py`, `download_video.py`, `scrape_smoke.py`, `update_ytdlp.py`) — call `configure_logging()` and `bind_run(uuid4().hex[:12])` at the top of `main()`, so a terminal run is fully traced.

## Step 4 — Instrument each pipeline stage (the event vocabulary)
Each module gets `log = get_logger(__name__)` and logs at stage boundaries. One
consistent naming scheme: `<area>.<action>.<outcome>`. Outcomes: `start`, `ok`,
`empty`, `fail`. Every `.fail` includes context + `exc_info=True` where an
exception exists. The full journey the owner described maps to:

| Stage | Module | Events (representative) |
|---|---|---|
| YouTube ingest | `ingest/youtube_oembed.py`, `discovery/source_signals.py` | `youtube.oembed.start\|ok\|fail` (url, title, channel); `signals.built` (title_clean, handle_guesses count) |
| Query building | `discovery/query_builder.py` | `query.battery.built` (platform, n_queries) |
| Search | `discovery/serp/searxng.py` | `serp.search.start\|ok\|empty\|fail` (query, backend, result_count) |
| Candidate filtering | `scripts/search_and_hydrate.py` | `candidates.found` (raw_count); `candidates.deduped` (before, after) |
| Hydration | `platforms/tiktok.py`, `hydration/oembed.py`, `hydration/html_fetch.py` | `hydrate.start` (url); `hydrate.oembed.ok\|miss`; `hydrate.scraper.ok\|blocked` (engine); `hydrate.result` (source, video_url_present) |
| Scraper engine | `scraping/scraper.py`, `scraping/engine.py` | `scrape.fetch.start\|ok\|fail` (engine, url) |
| Raw download | `scraping/download.py` | `download.stream.start\|ok\|fail` (url, bytes); `storage.upload.ok` (key, bytes) |
| yt-dlp download | `platforms/ytdlp.py` | `ytdlp.extract.*`, `ytdlp.download.*`, `ytdlp.selfheal.triggered`, `ytdlp.update.*` (defined in Plan 04) |

Replace the noisy `print()`/Crawlee-stat lines in the scripts with these
structured logs (keep only the final human-facing result `print`/JSON dump so the
CLI still returns clean machine-readable output on stdout, while all the
step-tracking goes through logging on stderr + files).

## Step 5 — Quiet the Crawlee stat spam
Crawlee logs its stat tables via the `crawlee*` stdlib loggers. Step 2 already
floors them at `LOG_THIRD_PARTY_LEVEL` (WARNING) so they vanish by default and
reappear at `LOG_LEVEL=DEBUG`. Confirm by running a script — the terminal should
show our clean `hydrate.*`/`scrape.*` events, not the boxed stat tables.

## Step 6 — Tests (`tests/test_logging.py`, new)
- `configure_logging()` is idempotent and attaches a console + (when `log_to_file`) two file handlers to the root logger.
- `_scrub_pii` redacts `email`/`api_key`/`cookie`/`authorization` keys.
- `bind_run("abc")` → a captured log event carries `run_id="abc"` (use `structlog.testing.capture_logs` or a caplog-style capture).
- A file handler actually writes JSON lines to `LOG_DIR` (use a tmp dir via monkeypatched settings).

## Step 7 — Docs
- Flip this plan → 🟢 Done in `Docs/Plans/README.md`.
- Add `Docs/Completed/06-observability-logging.md` (plain language) + index row.
- Add a short "Logs & debugging" section to the root `README.md`: where logs go (`logs/cdf.log`, `logs/cdf.errors.log`), how to turn up detail (`LOG_LEVEL=DEBUG`), and how to switch the terminal to JSON (`LOG_FORMAT=json`).

## Out of scope (future observability plan)
- OpenTelemetry traces / Prometheus metrics / a Grafana dashboard (§18 milestone 3). This plan is structured **logs** only — the foundation those build on.
- Log shipping to a central store (Loki/ELK). Files on disk for now.
- Per-request DB audit rows (`audit_events`) — separate from operational logs.

## Verification
1. `ruff` + `mypy app/infra` clean; `uv run pytest tests/test_logging.py` green.
2. **Watch a real run trace end-to-end:** `uv run python scripts/search_and_hydrate.py "<youtube url>"` now prints readable, ordered events on the terminal —
   `youtube.oembed.ok` → `query.battery.built` → `serp.search.ok` → `candidates.deduped` → per-candidate `hydrate.start/hydrate.result` — each line tagged with the same `run_id`, and **no** Crawlee stat tables.
3. `cat logs/cdf.log` shows the same events as one JSON object per line (grep by `run_id` to isolate one run); `logs/cdf.errors.log` contains only warnings/errors.
4. Force a failure (e.g. an unreachable SearXNG) and confirm a `serp.search.fail` event with the error appears on the terminal AND in `logs/cdf.errors.log`.
5. `LOG_LEVEL=DEBUG` surfaces third-party (Crawlee/httpx) detail; default hides it.
