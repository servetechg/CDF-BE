# 02 — Scraping foundation (Crawlee)

**Completed:** 2026-07-18 · **Related plan:** [Docs/Plans/01-scraping-crawlee.md](../Plans/01-scraping-crawlee.md)

## What this is

A reusable tool for fetching web pages and downloading files (like videos)
from the internet, built on top of an open-source scraping library called
**Crawlee**. This isn't yet wired up to Facebook, Instagram, or TikTok
specifically — it's the general-purpose "go get this page" machinery that
those platform-specific features will be built on top of next.

## Why it was built

To find reposted videos, the system eventually needs to visit pages on
Facebook, Instagram, and TikTok and pull out details (captions, thumbnails,
video files). Those sites are hard to scrape reliably — some content only
shows up after JavaScript runs, and some pages actively try to detect and
block automated visitors. Rather than write that machinery from scratch, we
adopted Crawlee, a mature open-source library that already solves the hard
parts (retrying, avoiding detection, downloading big files safely).

## How it works

There are **two ways to fetch a page**, and the system picks one per request:

1. **The "quiet" way (default, always on).** A regular request dressed up to
   look like it's coming from a real Chrome browser at the network level.
   Fast and cheap, but can't run JavaScript, so it won't work on pages that
   build their content client-side.
2. **The "full browser" way (off by default).** An actual, real, automated
   web browser (Chromium) — the same kind used for browser testing — visits
   the page, runs its JavaScript, and even disguises itself so it's harder to
   fingerprint as a bot. This is more powerful but heavier, slower, and
   carries more risk of a platform noticing and blocking it. Because of that
   risk, this mode is **switched off by default** and has to be turned on
   deliberately (`ENABLE_BROWSER_SCRAPING=true`) — the same safety pattern
   already used elsewhere in this project for other higher-risk techniques.

Both ways return the same simple result shape: "did it work, and here's what
we found" — so whatever code uses this later doesn't need to care which
method actually fetched the page.

There's also a **safe video/file downloader**: it streams a file down in
small pieces (rather than loading the whole thing into memory at once) and
stops immediately if the file turns out to be larger than an allowed limit,
so a huge or unexpected file can't accidentally fill up disk or memory.

### Two real bugs found and fixed while testing this

Testing wasn't just "run it once and see." Two subtle problems were found by
running the tool repeatedly (as it would be used in real, ongoing operation)
and checking the actual results, not just whether the code ran without
crashing:

- **Second request going silent.** The very first fetch in a given run
  worked, but a second one right after it would quietly return nothing —
  the underlying library was reusing some leftover internal state from the
  first request and thinking there was nothing left to do. Fixed by giving
  every single fetch its own clean, disposable workspace.
- **Accidentally saving files to disk.** A related fix above should have kept
  everything in memory only, but it turned out one internal step was falling
  back to writing temporary files to the server's disk instead. Caught by
  noticing an unexpected folder appear after running the tool, then fixed by
  being explicit about keeping that step in-memory too.

Both are the kind of bug that "looks fine" on a single test run and only
shows up once you actually use the tool the way it'll really be used — which
is why it was tested that way before calling it done.

## What's included

- A simple, reusable way to fetch any page's content, in either "quiet" or "full browser" mode.
- A safety switch keeping the riskier "full browser" mode off by default.
- A safe way to download a file/video with a hard size limit.
- A command-line tool (`scripts/scrape_smoke.py`) to manually try it against any URL.
- Settings for how many pages to fetch at once, how long to wait, and (optionally) which proxy servers to route through.

## What's NOT included yet

- Nothing platform-specific — there's no Facebook/Instagram/TikTok code yet, just the general-purpose fetching tool those will use.
- No ability to log in / act as a specific account.
- No automatic switching between proxy servers when one gets blocked.
- Running this inside the always-on background worker efficiently (right now each fetch spins up fresh, which is fine for occasional use but not yet optimized for high volume).

## Where to look in the code

- `app/scraping/` — the whole feature.
- `app/scraping/scraper.py` — the main "fetch a page" function everything else will call.
- `app/scraping/download.py` — the safe file/video downloader.
- `app/scraping/engine.py` — where the "quiet" vs. "full browser" choice is configured.
- `scripts/scrape_smoke.py` — a runnable example/demo.

## How it was verified

- Fetched a real, live web page successfully using both the "quiet" and "full browser" modes, in the same run, one after another (this is what originally exposed the "second request going silent" bug).
- Confirmed the safety switch actually blocks the "full browser" mode when it's turned off — no network request happens at all.
- Downloaded a real file from the internet into the project's file storage and confirmed the saved file matched exactly.
- Confirmed that trying to download a file bigger than the allowed limit stops immediately and cleans up after itself, leaving no partial file behind anywhere.
- All automated checks (tests, code style, type-safety) pass clean.
