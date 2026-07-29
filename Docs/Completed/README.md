# Completed Work

This folder is the running record of **what has actually been built**, in
plain language. Where [`Docs/Plans/`](../Plans/README.md) says "here's what
we're going to do," this folder says "here's what's done, and how it works."

Think of it as a feature-by-feature changelog with enough detail that anyone —
technical or not — can read one file and understand what exists, why it was
built, and what it doesn't do yet.

> **Convention:** one file per completed feature/milestone, numbered in the
> order it was finished. When a plan from `Docs/Plans/` is completed, it gets
> a matching entry here that explains the *result* in accessible terms (the
> plan explains the how; this explains the what and why, for a general reader).

## Index

| # | Feature | File | Completed |
|---|---------|------|-----------|
| 01 | Backend scaffold — the full project skeleton | [01-backend-scaffold.md](01-backend-scaffold.md) | 2026-07-18 |
| 02 | Scraping foundation (Crawlee) | [02-scraping-foundation.md](02-scraping-foundation.md) | 2026-07-18 |
| 03 | TikTok URL hydration | [03-tiktok-hydration.md](03-tiktok-hydration.md) | 2026-07-18 |
| 04 | Search-to-hydration pipeline (YouTube → TikTok candidates) | [04-search-and-hydrate-pipeline.md](04-search-and-hydrate-pipeline.md) | 2026-07-18 |
| 05 | Video download via yt-dlp (fixes the CDN "Access Denied" blocker) | [05-ytdlp-download.md](05-ytdlp-download.md) | 2026-07-20 |
| 06 | Observability & structured logging (end-to-end step tracking) | [06-observability-logging.md](06-observability-logging.md) | 2026-07-20 |
| 07 | TikTok candidate hydration, ranking & download | [07-tiktok-download-and-ranking.md](07-tiktok-download-and-ranking.md) | 2026-07-24 |
| 08 | Database persistence & scoring (foundational data pipeline) | [08-db-persistence-and-scoring.md](08-db-persistence-and-scoring.md) | 2026-07-25 |
| 09 | Gemini-generated search queries + enhanced matching | [09-gemini-queries-and-matching.md](09-gemini-queries-and-matching.md) | 2026-07-28 |
| 10 | Scale discovery to ~500 candidates/run, download+persist everything, durable Docker data | [10-scale-discovery-and-persistence.md](10-scale-discovery-and-persistence.md) | 2026-07-28 |

## When to add an entry

Add a new numbered file whenever a meaningful, working piece of the system
lands — a new module, a feature, a fix that changes behavior. Not every small
edit needs one; use judgment: if someone would ask "wait, when did we build
that?", it belongs here.

## Template

```markdown
# NN — <Feature name>

**Completed:** YYYY-MM-DD · **Related plan:** [Docs/Plans/NN-....md](../Plans/NN-....md) (if any)

## What this is

One or two plain-language sentences — what does this let the system do now
that it couldn't before?

## Why it was built

The problem or need this solves. What was missing without it.

## How it works

A short, accessible walkthrough — no need to read code to understand the
shape of it. Use bullet points and simple language. Diagrams/tables welcome.

## What's included

- Bullet list of concrete capabilities now working.

## What's NOT included yet

- Bullet list of things intentionally left out / deferred, and where that
  work is tracked (link to a Plans file if one exists).

## Where to look in the code

Key files/folders, one line each on what they do.

## How it was verified

What was actually run/tested to confirm this works (not just "tests pass" —
what real behavior was observed).
```
