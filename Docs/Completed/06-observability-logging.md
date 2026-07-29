# 06 — Observability & structured logging (end-to-end step tracking)

**Completed:** 2026-07-20 · **Related plan:** [Docs/Plans/05-observability-logging.md](../Plans/05-observability-logging.md)

## What this is

A consistent, always-on logging system that shows — in the terminal and in
log files on disk — every step the service takes on a run: taking in a
YouTube link, extracting its info, building search queries, searching the
web, looking at each candidate result, scraping/reading each one, downloading
video files, and storing them. Every failure anywhere in that chain is
recorded the same way, with enough detail to debug it after the fact.

## Why it was built

Before this, the service printed raw, unstructured debug output (including
noisy boxed statistics tables from the scraping library) with no consistent
way to answer "what did the last run actually do, step by step, and where
did it fail?" That makes debugging a production issue guesswork. This
milestone gives every run a traceable, readable story — and a permanent
written record of it — controlled entirely from the project's settings file
(`.env`), so detail level can be turned up or down without touching code.

## How it works

Every meaningful step in the pipeline now announces itself with a short,
consistent event name (e.g. "search started," "search succeeded," "hydration
failed") plus the relevant details (which URL, how many results, what error).
Every single run gets a short ID stamped onto all of its log lines, so if
five things are happening at once, or a customer reports one particular link
misbehaving, every line belonging to that one run can be pulled out cleanly.

Each event is written to two places at once:
- **The terminal**, in a clean, readable, colored format — so running the
  project live shows a real-time story of what it's doing.
- **Log files on disk** (`logs/cdf.log` for everything, `logs/cdf.errors.log`
  for warnings/failures only), as one line of structured data per event — so
  the history can be searched later, and doesn't depend on someone having
  been watching the terminal at the time.

Log files rotate automatically (capped size, a handful of backups kept) so
they never grow without bound. Noisy internal chatter from the third-party
libraries this project depends on is hidden by default (it was drowning out
our own step-by-step story) but can be switched back on with one setting when
deeper debugging is needed.

## What's included

- A single logging setup used everywhere: the web API, the background workers, and every command-line script.
- A consistent naming pattern for events across the whole pipeline (search, hydration, scraping, downloading, storage), so the same habits apply everywhere.
- Every run tagged with its own ID, so one run's full story can be isolated from everything else happening at the same time.
- Dual output: readable terminal text *and* structured JSON files, from the same log calls — no duplicate code.
- Automatic file rotation, so logs don't grow forever.
- A separate "failures only" log file, so problems are easy to spot without wading through routine activity.
- Everything controlled from `.env`: how much detail to show, whether to write files at all, where files go, and how big they get before rotating.
- Third-party library noise hidden by default, restorable with one setting.

## What's NOT included yet

- No dashboards, metrics, or alerting (e.g. Grafana/Prometheus) — this is the logging foundation those would sit on top of, not those tools themselves.
- Logs are not shipped anywhere central yet — they live as files on whichever machine is running the service.
- No permanent database record of each run (separate from these operational logs) — that would be a different, audit-focused feature.

## Where to look in the code

- `app/infra/logging.py` — the whole logging setup: `configure_logging()`, `get_logger()`, `bind_run()`/`clear_run()` for the per-run ID.
- Every pipeline module (search, hydration, scraping, downloading) now calls `get_logger()` and logs at each meaningful step.
- `.env.example` — the `LOG_*` settings, with comments on what each one does.

## How it was verified

- Ran the real search-to-hydration pipeline against a real YouTube link and
  watched the entire journey print live on the terminal in order — from
  reading the YouTube link, through building search queries, searching,
  finding candidates, and hydrating each one — with every single line tagged
  with the same run ID.
- Confirmed the exact same events landed in the log file on disk as
  structured data, and that only the warnings/failures from that run also
  appeared in the separate failures-only file.
- Found and fixed a real bug during that same verification: the noisy boxed
  statistics tables from the scraping library were supposed to be silenced by
  the third-party noise setting, but kept appearing anyway. Traced it to the
  scraping library naming its internal loggers differently than expected —
  fixed by explicitly listing those internal names, then re-ran and confirmed
  the terminal showed only our own clean step-by-step story, zero noise
  tables.
- All automated checks (tests, code style, type-safety) pass clean.
