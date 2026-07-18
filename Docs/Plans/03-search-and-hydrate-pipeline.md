# Plan 03 — Search-to-hydration pipeline (YouTube → TikTok candidates)

**Status:** 🟢 Done · **Belongs to:** Phase 3 · Scope agreed with owner.

## Completion notes

Implemented as specced. The end-to-end pipeline was proven against a real
YouTube video and real search infrastructure — `dQw4w9WgXcQ` → oEmbed → 5
real SearXNG queries → 3 real, correctly-matched `@rickastleyofficial`
TikTok URLs → all 3 fully hydrated with real captions/handles/thumbnails.
Three real bugs were found and fixed during that verification, not invented
after the fact:

1. **A pre-existing test asserted a guarantee this layer can't make.**
   `test_never_searches_fyp` expected `build_query_battery`/`_dork` to filter
   out `#fyp`/`#viral`, but that filtering is an *upstream* responsibility
   (IDF-ranking in `compute_source_signals`, still a stub) — `_dork` has no
   hashtag-frequency knowledge and never should. Fixed by rewriting the test
   to assert what this layer actually owns (pass-through), and clarified the
   ownership boundary in `query_builder.py`'s docstring.
2. **`canonicalize_url` stripping `www.` broke TikTok's oEmbed outright.**
   Every hydration in the first live run failed with a `400` from
   `tiktok.com/oembed` — traced to the canonicalized (non-www) URL being
   passed downstream; TikTok's oEmbed endpoint rejects the non-www form.
   Fixed by no longer stripping `www.` in `canonicalize_url` (case-insensitive
   comparison already catches `WWW.`/`www.` variants for dedup purposes
   without needing to remove it) — a "canonical" URL that breaks its own
   downstream use isn't canonical.
3. **The DOM video-URL fallback could return an unusable `blob:` URL.**
   TikTok's player uses MediaSource Extensions; `<video>.currentSrc` often
   resolves to a `blob:` reference that only exists inside that one live
   browser tab and can never be fetched over plain HTTP. Silently reporting
   it as `video_url` would be worse than reporting nothing — a later download
   step would fail confusingly instead of knowing cleanly no direct URL was
   found. Fixed by rejecting `blob:`/`data:` sources in `_dom_video_src`.
   **Net effect:** for TikTok specifically, a genuinely fetchable direct
   video URL currently comes only from the embedded JSON's `playAddr` when
   that parses successfully — DOM inspection catches real `<video src>` cases
   but not MSE-based playback. Real network-request interception (still
   documented as future work, not built) is the correct next escalation if a
   reliably fetchable URL is needed even when JSON parsing fails.

SearXNG (self-hosted, free) was brought online via
`docker compose --profile search up -d searxng`, confirmed live with a real
`curl .../search?format=json` call, and its response shape (`results[].url`
/`.title`/`.content`) matched the implementation on the first try.

## Context

Plan 02 proved single-URL hydration works (paste a TikTok URL, get real
data back). The owner's actual target workflow is bigger: **given a YouTube
video, find TikTok reposts of it automatically.** That means: pull basic
details off the YouTube video, use them to build a search query, run that
search for real, collect every TikTok video link the results contain, and
hydrate *each one* — full details plus, critically, the exact video file URL
(needed later to download the video for similarity comparison against the
source).

This plan wires that whole chain together for the first time, end to end,
runnable from the terminal. It also hardens video-URL extraction (Plan 02's
completion notes flagged the JSON-parsing approach as the fragile part), and
brings SearXNG online as the real, free, self-hosted search backend — no paid
API keys, matching the owner's requirement to build on open-source/free
tooling only.

**Scope agreed with owner:**
1. **YouTube source signals via oEmbed**, not the paid/quota-tracked Data
   API. Same zero-setup pattern already used for TikTok (Plan 02) — no API
   key, no Redis quota infra needed. The full official `videos.list`
   integration (`app/ingest/youtube_meta.py`) stays a stub for a later phase
   when real metadata (tags, stats, description) is actually needed.
2. **SearXNG as the search backend** — free, open-source, self-hosted,
   already scaffolded in `docker-compose.yml`. No Serper/Brave (paid). Since
   there's only one, free, unlimited backend in play, this plan skips the
   Redis-backed multi-backend budget/rotation machinery (`infra/budget.py`,
   `discovery/serp/rotation.py`'s `Budget` class) — there's no spend to
   ration. That rotation layer remains real, documented, future work for when
   paid backends are actually added.
3. **Video-URL extraction hardened with a DOM-based fallback.** When the
   embedded JSON blob doesn't yield a `video_url` (TikTok's page shape
   drifts, or partial blocking), read the real `<video>` element's resolved
   source directly off the rendered page. This is the browser telling us
   exactly what it's actually playing — more robust than parsing one
   specific, unstable JSON path. Full network-request interception is *not*
   built this pass (would require extending `app/scraping/scraper.py`'s
   public API for pre-navigation hooks); documented as a future escalation
   if DOM inspection proves insufficient in practice, same posture as Plan
   01's deferred proxy/session escalations.
4. Standalone terminal feature — still no DB/API/worker wiring (Phase 0
   remains not done).

## Reuse (already built — do not reinvent)
- `app.scraping.fetch(url, extractor, *, engine)` — `app/scraping/__init__.py`.
- `app.platforms.tiktok.hydrate(url)` — the full oEmbed+scraper ladder from Plan 02, unchanged, called once per candidate URL.
- `app.ingest.url_parser.canonicalize` — YouTube video-ID extraction, `app/ingest/url_parser.py`.
- `app.infra.http.get_client()` — shared httpx client for oEmbed/SearXNG calls.
- The `SourceSignals` dataclass shape — `app/discovery/source_signals.py` (already defined, just needs a populating function that doesn't require a DB row).
- The `PLATFORM_DOMAINS` / ranked-terms shape already in `discovery/query_builder.py` — only `_dork()` is unimplemented.

---

## Step 1 — `app/ingest/youtube_oembed.py` (new)

Mirrors `app/platforms/hydration/oembed.py`'s TikTok pattern exactly: zero
key, `None` (never raise) on any miss.

```python
"""YouTube's own keyless oEmbed endpoint. Zero-setup alternative to the
official Data API (`youtube_meta.py`, still a stub) — enough to build a
search query (title + channel name) without YOUTUBE_API_KEY or Redis quota
tracking. See Docs/Plans/03-search-and-hydrate-pipeline.md.
"""

from __future__ import annotations

import httpx

from app.infra.http import get_client

YOUTUBE_OEMBED_URL = "https://www.youtube.com/oembed"


async def youtube_oembed(url: str) -> dict | None:
    """Returns `{"title", "author_name", "thumbnail_url"}` or `None`."""
    client = get_client()
    try:
        resp = await client.get(YOUTUBE_OEMBED_URL, params={"url": url, "format": "json"})
    except httpx.HTTPError:
        return None
    if resp.status_code != 200:
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    if not data.get("title"):
        return None
    return {
        "title": data.get("title"),
        "author_name": data.get("author_name"),
        "thumbnail_url": data.get("thumbnail_url"),
    }
```

---

## Step 2 — `app/discovery/source_signals.py` — add a URL-based builder

Keep the existing (DB-oriented, still-stubbed) `compute_source_signals` as
is — it's correctly scoped for Phase 1. Add a new function alongside it that
builds a `SourceSignals` straight from a YouTube URL via oEmbed, with basic
text cleanup (no spaCy/NLP dependency — noun-phrase chunking and hashtag
extraction stay empty; oEmbed has no description to draw them from anyway).

```python
# add to app/discovery/source_signals.py

import re

from app.ingest.youtube_oembed import youtube_oembed

_STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "for", "to", "and", "or",
    "is", "it", "this", "that", "with", "how", "why", "what",
}


def _clean_title(title: str) -> str:
    # strip emoji/most punctuation, collapse whitespace
    cleaned = re.sub(r"[^\w\s'-]", " ", title, flags=re.UNICODE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _content_words(title_clean: str) -> str:
    words = [w for w in title_clean.split() if w.lower() not in _STOPWORDS]
    return " ".join(words)


def _handle_guesses(channel_name: str) -> list[str]:
    base = re.sub(r"[^a-z0-9]", "", channel_name.lower())
    if not base:
        return []
    return [base, f"{base}official", f"{base}tv"]


async def compute_source_signals_from_url(youtube_url: str) -> SourceSignals | None:
    """Zero-key alternative to `compute_source_signals` — builds what we can
    from oEmbed alone. Returns `None` if oEmbed has nothing (private/deleted
    video, or a transient failure)."""
    data = await youtube_oembed(youtube_url)
    if data is None:
        return None
    title_clean = _clean_title(data["title"])
    channel_name = data.get("author_name") or ""
    return SourceSignals(
        title_clean=title_clean,
        title_content_words=_content_words(title_clean),
        channel_name=channel_name,
        handle_guesses=_handle_guesses(channel_name),
        thumbnail_phashes={"oembed": data.get("thumbnail_url") or ""},
    )
```

---

## Step 3 — `app/discovery/query_builder.py` — implement `_dork`

```python
def _dork(ranked_terms: list[str], domains: list[str], cap: int) -> list[str]:
    domain_clause = " OR ".join(f"site:{d}" for d in domains)
    queries: list[str] = []
    seen: set[str] = set()
    for term in ranked_terms:
        term = term.strip()
        if not term or term in seen:
            continue
        seen.add(term)
        queries.append(f"({domain_clause}) {term}")
        if len(queries) >= cap:
            break
    return queries
```

No other changes needed in this file — `build_query_battery` already calls
`_dork` correctly and already skips platforms we're not targeting if the
caller only asks for `"tiktok"` (the orchestration script below will call
`build_query_battery` and just use `battery["tiktok"]`).

---

## Step 4 — `app/discovery/dedupe.py` — implement `canonicalize_url`

```python
from urllib.parse import urlparse, urlunparse


def canonicalize_url(url: str) -> str:
    """Strips tracking params, normalizes scheme/host casing/trailing slash."""
    parsed = urlparse(url)
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parsed.path.rstrip("/") or "/"
    return urlunparse(("https", netloc, path, "", "", ""))
```

---

## Step 5 — `app/discovery/serp/searxng.py` — implement `search`

```python
"""Self-hosted SearXNG backend. See Docs/Plans/03-search-and-hydrate-pipeline.md
and Docs/Plans/01-scraping-crawlee.md's sibling doc, DOCKER.md.
"""

from __future__ import annotations

import httpx

from app.config import settings
from app.discovery.serp.base import SerpResult
from app.infra.http import get_client


async def search(query: str, num: int = 10) -> list[SerpResult]:
    client = get_client()
    try:
        resp = await client.get(
            f"{settings.searxng_url.rstrip('/')}/search",
            params={"q": query, "format": "json"},
        )
    except httpx.HTTPError:
        return []
    if resp.status_code != 200:
        return []
    try:
        data = resp.json()
    except ValueError:
        return []
    results = data.get("results", [])[:num]
    return [
        SerpResult(url=r["url"], title=r.get("title"), snippet=r.get("content"))
        for r in results
        if r.get("url")
    ]
```

**Verify the response shape against a real running instance** during
implementation (SearXNG's JSON shape is stable but confirm field names —
same caveat as Plan 02's TikTok JSON path).

---

## Step 6 — Harden video-URL extraction: DOM fallback in `html_fetch.py`

Add a fallback that reads the real `<video>` element's resolved source when
the JSON parse doesn't produce one. Only applies to the browser engine (the
HTTP engine never renders a `<video>` element).

```python
# add to app/platforms/hydration/html_fetch.py

async def _dom_video_src(context: Any) -> str | None:
    try:
        src = await context.page.evaluate(
            "() => { const v = document.querySelector('video'); "
            "return v ? (v.currentSrc || v.src || null) : null; }"
        )
    except Exception:  # page/context gone, evaluate failed — treat as a miss
        return None
    return src or None


async def _extract_browser(context: Any) -> dict[str, Any]:
    try:
        await context.page.wait_for_selector(_SCRIPT_SELECTOR, timeout=5000)
    except Exception:
        raw = None
    else:
        locator = context.page.locator(_SCRIPT_SELECTOR)
        raw = await locator.text_content() if await locator.count() else None

    parsed = _parse_universal_data(raw)
    if not parsed.get("video_url"):
        dom_src = await _dom_video_src(context)
        if dom_src:
            parsed = {**parsed, "video_url": dom_src}
    return parsed
```

**Known limitation, worth stating plainly:** TikTok's `<video>` element may
only get a real resolved `src` once the browser actually starts buffering
it, which can depend on autoplay policy / scroll-into-view. This fallback
improves the odds meaningfully but isn't a 100% guarantee — full network
request interception (documented, not built) would be the next escalation
if this proves insufficient once used at volume.

---

## Step 7 — `scripts/search_and_hydrate.py` (new) — the end-to-end pipeline

```python
#!/usr/bin/env python3
"""Given a YouTube URL, find and hydrate TikTok candidates that might be a
repost of it — the full search-to-hydration pipeline, runnable from the
terminal. See Docs/Plans/03-search-and-hydrate-pipeline.md.

    uv run python scripts/search_and_hydrate.py <youtube_url> [--limit N]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from dataclasses import asdict

from app.discovery.dedupe import canonicalize_url, dedupe
from app.discovery.query_builder import build_query_battery
from app.discovery.serp.searxng import search as searxng_search
from app.discovery.source_signals import compute_source_signals_from_url
from app.platforms.tiktok import hydrate as hydrate_tiktok

_TIKTOK_VIDEO_RE = re.compile(r"tiktok\.com/@[\w.-]+/video/\d+")


async def _find_candidates(youtube_url: str, limit: int) -> list[str]:
    signals = await compute_source_signals_from_url(youtube_url)
    if signals is None:
        print("error: could not fetch YouTube video details (private/deleted/blocked)")
        return []

    battery = build_query_battery(signals)
    queries = battery.get("tiktok", [])
    if not queries:
        print("error: not enough signal to build a search query for this video")
        return []

    print(f"searching {len(queries)} quer{'y' if len(queries) == 1 else 'ies'} via SearXNG...")
    all_urls: list[str] = []
    for query in queries:
        results = await searxng_search(query, num=10)
        all_urls.extend(r.url for r in results)

    tiktok_urls = [u for u in all_urls if _TIKTOK_VIDEO_RE.search(u)]
    return dedupe(tiktok_urls)[:limit]


async def _run(youtube_url: str, limit: int) -> list[dict]:
    candidates = await _find_candidates(youtube_url, limit)
    if not candidates:
        print("no TikTok video candidates found.")
        return []

    print(f"found {len(candidates)} candidate(s); hydrating each...")
    results = []
    for url in candidates:
        obs = await hydrate_tiktok(url)
        results.append(asdict(obs))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("youtube_url", help="the source YouTube video URL")
    parser.add_argument("--limit", type=int, default=5, help="max candidates to hydrate")
    args = parser.parse_args()

    results = asyncio.run(_run(args.youtube_url, args.limit))
    print(json.dumps(results, indent=2, default=str, ensure_ascii=False))
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main())
```

Note: `canonicalize_url`/`dedupe` are applied to the TikTok candidate URLs
found in search results, not to the search query strings themselves.

---

## Step 8 — Tests

`tests/test_query_builder.py` (un-skip and extend the existing stub):
```python
def test_dork_skips_empty_terms_and_caps() -> None:
    out = _dork(["", "  ", "real term", "another"], ["tiktok.com"], cap=1)
    assert out == ["(site:tiktok.com) real term"]
```

`tests/test_dedupe.py` (new):
```python
def test_canonicalize_url_strips_www_and_trailing_slash() -> None:
    assert (
        canonicalize_url("https://WWW.TikTok.com/@user/video/123/")
        == "https://tiktok.com/@user/video/123"
    )


def test_dedupe_removes_duplicates_after_canonicalization() -> None:
    urls = ["https://www.tiktok.com/@u/video/1", "https://tiktok.com/@u/video/1/"]
    assert dedupe(urls) == ["https://tiktok.com/@u/video/1"]
```

`tests/test_adapters/test_youtube_oembed.py` (new, respx-mocked, mirrors
Plan 02's oEmbed test pattern):
```python
@respx.mock
async def test_youtube_oembed_maps_fields() -> None:
    respx.get("https://www.youtube.com/oembed").mock(
        return_value=httpx.Response(
            200, json={"title": "a cabin in the woods", "author_name": "Marcus Builds",
                       "thumbnail_url": "https://i.ytimg.com/x.jpg"}
        )
    )
    data = await youtube_oembed("https://www.youtube.com/watch?v=abc123")
    assert data == {
        "title": "a cabin in the woods",
        "author_name": "Marcus Builds",
        "thumbnail_url": "https://i.ytimg.com/x.jpg",
    }
```

`tests/test_adapters/test_searxng.py` (new, respx-mocked):
```python
@respx.mock
async def test_searxng_search_maps_results() -> None:
    respx.get("http://localhost:8888/search").mock(
        return_value=httpx.Response(
            200, json={"results": [{"url": "https://tiktok.com/@u/video/1",
                                     "title": "t", "content": "c"}]}
        )
    )
    results = await search("site:tiktok.com test")
    assert results[0].url == "https://tiktok.com/@u/video/1"
```

Network-tagged live test (deselected by default):
```python
@pytest.mark.network
async def test_dom_video_fallback_on_real_page() -> None:
    """Requires ENABLE_BROWSER_SCRAPING=true and a running Chromium."""
    ...
```

---

## Step 9 — Bring SearXNG online (infra, not code)

```bash
docker compose --profile search up -d searxng   # generates ./searxng/settings.yml on first run
```
Then edit the generated `./searxng/settings.yml`:
```yaml
search:
  formats:
    - html
    - json
```
```bash
docker compose --profile search up -d searxng   # restart to pick up the config change
```
This matches the step already documented in `DOCKER.md`.

---

## Step 10 — Docs (owner conventions)
- Flip this plan's status to 🟢 Done in [README.md](README.md).
- On completion, add `Docs/Completed/04-search-and-hydrate-pipeline.md` (plain language) + its index row.

## Out of scope
- Full official YouTube Data API integration + Redis quota tracking (`youtube_meta.py` stays a stub).
- Serper/Brave backends and the budget-aware multi-backend rotation (`serp/rotation.py`, `infra/budget.py`) — no paid credentials, no spend to ration with SearXNG alone.
- Network-request interception for video-URL extraction (documented escalation, not built).
- Instagram/Facebook (still TikTok-only).
- Actually downloading the found videos in bulk (Plan 02's `--download` flag already proves the mechanism per-URL; wiring it into this batch script is a trivial follow-up, deliberately left out to keep this plan's diff reviewable).
- DB/API/worker wiring.

## Verification
1. `uv run ruff check app scripts tests` and `uv run mypy app` clean.
2. Unit tests (dork capping, canonicalize/dedupe, oEmbed mapping, SearXNG mapping) pass with no network.
3. Bring SearXNG online per Step 9; confirm `curl "http://localhost:8888/search?q=test&format=json"` returns JSON.
4. **The real demo:** `uv run python scripts/search_and_hydrate.py "<a real youtube url>"` — prints the search queries tried, the TikTok candidate URLs found, and a fully hydrated `RawObservation` per candidate (title/handle/thumbnail always, video_url when the scraper rung succeeds — exercising the new DOM fallback).
5. Honest reporting either way: if SearXNG's underlying engines get CAPTCHA'd from this host (a known risk noted in the existing design doc, §5.3), the script should print zero candidates cleanly rather than crash — confirm that failure path too, not just the happy path.
