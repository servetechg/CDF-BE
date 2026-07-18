# Implementation Plans

This folder holds **every implementation plan** for `cdf-backend` — one file per
plan. Each plan captures *why* the work is being done, the approach, the concrete
steps, and how to verify it. The authoritative system design lives in
[../Context/02-backend.md](../Context/02-backend.md); these plans turn that design into running code.

> **Convention:** one plan per file, numbered. Section references like `§9` point
> into [../Context/02-backend.md](../Context/02-backend.md). When a plan is finished, flip its
> status in the table below to 🟢 Done.

## Status index

| # | Plan | File | Status |
|---|------|------|--------|
| 00 | Build roadmap (phases 0–6) | [00-build-roadmap.md](00-build-roadmap.md) | 🟡 In progress |
| 01 | Scraping module on Crawlee | [01-scraping-crawlee.md](01-scraping-crawlee.md) | 🟢 Done |
| 02 | TikTok URL hydration (first runnable feature) | [02-tiktok-hydration.md](02-tiktok-hydration.md) | 🟢 Done |
| 03 | Search-to-hydration pipeline (YouTube → TikTok candidates) | [03-search-and-hydrate-pipeline.md](03-search-and-hydrate-pipeline.md) | 🟢 Done |

Legend: 🔵 Planned · 🟡 In progress · 🟢 Done · ⏸️ Paused

## Adding a new plan

Create `NN-short-title.md` in this folder, add a row to the table above, and keep
it dependency-honest against the roadmap phases. Skeleton:

```markdown
# Plan NN — <title>

**Status:** 🔵 Planned · **Belongs to:** Phase <X>

## Context
Why this work exists — the problem, what prompted it, the intended outcome.

## Decisions locked
1. …

## Steps
1. …

## Out of scope
…

## Verification
How to prove it works end-to-end (run it, tests, MCP tools).
```
