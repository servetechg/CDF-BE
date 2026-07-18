# 04 — Search-to-hydration pipeline (YouTube → TikTok candidates)

**Completed:** 2026-07-18 · **Related plan:** [Docs/Plans/03-search-and-hydrate-pipeline.md](../Plans/03-search-and-hydrate-pipeline.md)

## What this is

The full loop the product exists to run: paste a YouTube video link in, and
the system automatically finds TikTok videos that might be connected to it —
by pulling basic details off the YouTube video, searching for matching TikTok
content, and then fetching full details on every match it finds. Previous
milestones proved the pieces individually (fetch one video's details, scrape
one page); this milestone connects them into one real, working chain.

## Why it was built

Knowing how to hydrate one TikTok URL you already have is only half the
product. The other half — arguably the important half — is *finding* those
URLs in the first place, starting from nothing but a YouTube link. This
closes that gap using entirely free, open-source tooling: no paid search
API, no paid YouTube API key, matching the project's requirement to build on
open-source and free services wherever possible.

## How it works

1. **Learn about the YouTube video**, using the same free "official info
   card" trick as TikTok (no API key, no setup) — gets the title and
   channel name.
2. **Turn that into search queries** — a ranked list of ways to search for
   this video specifically on TikTok, most-precise first (exact title +
   creator name, then looser variations).
3. **Actually run those searches**, for real, using a self-hosted, free,
   open-source search engine (SearXNG) that this project already had
   scaffolded but never turned on. No Google/Bing account, no API key, no
   monthly bill — it's a small program we run ourselves that aggregates
   results from many search engines at once.
4. **Filter the results down** to just real TikTok video links, and remove
   duplicates.
5. **Fetch full details on every one found** — reusing the hydration work
   from the previous milestone, so each candidate comes back with its real
   caption, creator, thumbnail, and (when obtainable) a direct video link.

This is genuinely the first time in the project someone can go from "here's
a YouTube video" to "here are TikTok videos that might be related to it,
with real details on each" — start to finish, for free.

## What's included

- A runnable terminal command: give it a YouTube URL, get back a list of hydrated TikTok candidates.
- Real, working search via a self-hosted free search engine — no paid API anywhere in the chain.
- Automatic deduplication of search results.
- A hardened attempt at getting the *direct downloadable video link* for each candidate, with an honest fallback: if the primary method doesn't find one, it tries a second method (reading what the video player itself is actually showing); if neither works, it says so plainly instead of guessing.
- Automated tests proving the query-building, deduplication, and data-fetching logic all work correctly without needing the internet.

## What's NOT included yet

- Instagram and Facebook — same idea, not built yet.
- The full paid-tier search backends (Google via Serper, Brave) — deliberately skipped since they cost money and the free self-hosted option already works; that door stays open for later if needed.
- The full official YouTube data lookup (with view counts, description, tags) — this uses the free "info card" version, which is enough to build a search query but not the richer detail set.
- Actually downloading the videos in bulk — the mechanism to download a single video already exists from the previous milestone; wiring "download every candidate automatically" wasn't done this pass to keep the change small and reviewable.
- Saving any of this to a database — still a standalone terminal tool.

## Where to look in the code

- `scripts/search_and_hydrate.py` — the runnable command that ties everything together.
- `app/ingest/youtube_oembed.py` — the free YouTube "info card" lookup.
- `app/discovery/query_builder.py` — turns video details into search queries.
- `app/discovery/serp/searxng.py` — talks to the self-hosted search engine.
- `app/discovery/dedupe.py` — cleans up and deduplicates the URLs found.
- `app/platforms/hydration/html_fetch.py` — the hardened video-link extraction, including the new fallback.

## How it was verified

- Ran the full pipeline against a real, famous YouTube video and watched it
  work end to end: it correctly learned the video's title and artist, built
  five real search queries, ran them against the self-hosted search engine,
  and came back with three genuine TikTok videos from the artist's own
  official account — each with real captions, real thumbnails, and correct
  details. Not placeholder data.
- Found and fixed three real problems along the way, exactly the kind of
  thing this process is meant to catch before they'd cause confusion later:
  - A leftover test from earlier in the project was checking for a safety
    rule that actually belongs to a different, not-yet-built part of the
    system — fixed by correcting the test to check what this part is
    actually responsible for.
  - The very first full run failed completely — every single video came back
    empty. Traced it to a URL-cleanup step being *too* aggressive: it was
    quietly rewriting URLs in a way that broke TikTok's own official
    info-lookup service. Fixed, and confirmed fixed by re-running the exact
    same real video and getting real data back for all three candidates the
    second time.
  - Discovered that TikTok's video player sometimes uses a technique where
    the "video link" visible in the page is actually a temporary reference
    that only works inside that one browser window — not a real, shareable
    download link. Rather than quietly report that fake-looking-real link,
    the system was fixed to recognize and reject it, so it only ever reports
    a video link when it's a genuinely usable one.
- Brought the self-hosted search engine online for the first time in this
  project and confirmed it returns real search results with a direct request,
  before wiring code up to it.
- All automated checks (tests, code style, type-safety) pass clean.
