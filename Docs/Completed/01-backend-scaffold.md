# 01 — Backend scaffold: the full project skeleton

**Completed:** 2026-07-18 · **Related plan:** [Docs/Plans/00-build-roadmap.md](../Plans/00-build-roadmap.md)

## What this is

The complete folder-and-file structure for the backend — every piece the
system will eventually need, laid out and connected, even though most of the
actual "smart" logic inside each piece isn't written yet. Think of it as the
building's frame, plumbing, and wiring all installed and inspected, before
the rooms are furnished.

## Why it was built

Before writing any real feature, the project needed an agreed shape: where
does the code that talks to YouTube live? Where does the code that scores a
match live? Where does the database schema live? Building this shape first —
and getting it right — means every feature added afterward has an obvious
home, instead of code piling up in whatever file was open at the time.

## How it works

The backend is one Python codebase (`app/`) that runs as **three separate
processes** from the same code:

- **`api`** — the web server. Handles requests like "check this YouTube URL."
- **`worker`** — does the actual finding-and-scoring work in the background,
  so the website never has to sit and wait.
- **`media-worker`** — a slower, heavier worker just for video/audio analysis
  (downloading clips, comparing soundtracks, etc.), kept separate so a
  30-minute video job never blocks quick everyday requests.

Inside `app/`, the code is organized by *what job it does*, not by what type
of file it is — e.g. everything about "understanding a YouTube video" lives
together, everything about "scoring how confident we are" lives together.
The full breakdown of every folder is documented in the project
[README.md](../../README.md#folder-by-folder).

A database schema (in Postgres) was also fully designed and wired up —
tables for videos, jobs, candidates (possible reposts), scores, leads, and
outreach drafts — along with the migration tooling (Alembic) that creates
those tables.

## What's included

- All three process entry points (`api`, `worker`, `media-worker`), building and running.
- The REST API routes (create/check an analysis job, manage candidates, leads, drafts, media, provider settings) — wired up and responding, though most don't do real work yet.
- The complete database schema and the migration that creates it.
- The scoring math for "how confident are we this is a match" — this one is fully implemented and tested, not just scaffolded.
- State-tracking logic for job status and provider status (e.g. distinguishing "we searched and found nothing" from "our search broke").
- A starting test suite — some tests run for real today, others are placeholders marked with the milestone that will complete them.
- Full project documentation in the root [README.md](../../README.md).

## What's NOT included yet

- Actually fetching real YouTube video details.
- Actually searching Facebook/Instagram/TikTok for reposts.
- Most of the comparison signals (only the scoring math exists; the things that measure "does this thumbnail match" etc. are stubbed).
- The heavy video/audio analysis pipeline.
- Connecting the API to a live database for real reads/writes (see [Docs/Plans/00-build-roadmap.md](../Plans/00-build-roadmap.md), Phase 0).

These are intentionally deferred — see the [build roadmap](../Plans/00-build-roadmap.md) for the order they'll be tackled in.

## Where to look in the code

- `app/main.py` — the web server's entry point.
- `app/database_models.py` — every database table.
- `app/routers/` — the API endpoints.
- `app/scoring/confidence.py` — the one piece of "smart" logic that's fully real today.
- `README.md` (project root) — the complete, up-to-date map of every folder.

## How it was verified

- The web server starts and responds to real HTTP requests (health check and every route confirmed reachable).
- The full automated test suite runs cleanly (tests for finished pieces pass for real; tests for unfinished pieces are clearly marked as not-yet-ready rather than silently skipped without explanation).
- Code style and type-safety checks (`ruff`, and later `mypy` for new code) pass clean.
