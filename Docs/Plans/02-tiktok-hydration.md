# Plan 02 — TikTok URL hydration (first runnable feature)

**Status:** 🟢 Done · **Belongs to:** Phase 3 · Scope agreed with owner.

## Completion notes

Implemented exactly as specced. One real-world finding from verification,
worth recording for whoever touches this next:

- **The browser rung is genuinely fragile against TikTok's WAF, as
  predicted.** The very first live test with `ENABLE_BROWSER_SCRAPING=true`
  pulled the complete real page (424KB, script tag present, JSON parsed
  cleanly — caption, stats, duration, video URL all extracted correctly),
  proving the scraper mechanism works end to end. Repeated rapid requests in
  the same short session then triggered TikTok's WAF/rate-limiting, and
  subsequent browser-engine attempts got a either a challenge stub page or an
  empty hydration. This is expected adversarial behavior, not a bug — it's
  exactly why proxy/backoff escalation is called out as separate, later,
  out-of-scope work below.
- **One real fix landed during verification:** `_extract_browser` originally
  grabbed the `__UNIVERSAL_DATA_FOR_REHYDRATION__` script tag immediately
  after navigation. TikTok injects that tag via client-side hydration, which
  can lag slightly behind page load, so the extractor could race ahead of it
  and see an empty DOM even on a clean (non-blocked) run. Fixed by having it
  `wait_for_selector(..., timeout=5000)` before reading, treating a timeout
  as the same "scraper got nothing" outcome as any other miss.
- **The oEmbed rung carried the demo reliably throughout** — every single
  run returned real title/handle/thumbnail data, never blocked, exactly the
  safety net it was designed to be. This is the concrete proof the two-source
  ladder design was the right call: even while the scraper rung was actively
  being rate-limited by TikTok, `scripts/hydrate_url.py` still printed real,
  correct data every time.
- All verification steps below passed: `ruff`, `mypy`, the full offline test
  suite, and the live CLI demo (oEmbed path proven repeatedly; scraper path
  proven once at full fidelity, then rate-limited exactly as the design
  anticipates).

## Context

Nothing in the product runs end-to-end yet — the API routes and pipeline are
all `NotImplementedError` stubs. The only working piece is the Crawlee scraping
foundation (`app/scraping/`, see [01-scraping-crawlee.md](01-scraping-crawlee.md)),
proven against `example.com`. The owner wants to (a) see real functionality
from the terminal and (b) watch the scraper pull real data off an actual
target site.

This delivers the **first real slice of the product pipeline**: given a real
TikTok URL, fetch structured facts about it (caption, author handle, thumbnail,
duration, stats, video-file URL) and print them — runnable from the terminal,
no database, no frontend. Fills in the `app/platforms/` hydration stubs; is a
genuine step of the main job (hydration = step 8 of §11).

**Scope (agreed with owner):** TikTok only. No Meta credentials. Crawlee is the
primary scraper; oEmbed is a free, unblockable supplement. Standalone terminal
feature — no DB / API wiring (that's Phase 0).

## The hydration ladder

For a TikTok URL, gather from two sources and **merge** into one
`RawObservation`, recording which source produced what:

1. **oEmbed — reliable baseline (not scraping).** Plain GET to TikTok's keyless
   `https://www.tiktok.com/oembed?url=<url>`. Gives title, author, thumbnail.
   Never blocked, zero setup. Guarantees we always see *something*.
2. **Crawlee — the rich data (workhorse).** `app.scraping.fetch(...)` loads the
   page; the extractor pulls the embedded `__UNIVERSAL_DATA_FOR_REHYDRATION__`
   JSON (full caption, author, duration, cover, stats, createTime, video
   `playAddr`). `http` engine first (gated by `ENABLE_HTML_FETCH`), then
   `browser` (gated by `ENABLE_BROWSER_SCRAPING`). May be blocked depending on
   host — handled gracefully.
3. **thin.** Both failed → `RawObservation` with `evidence_hints="thin"` in
   payload. A correct outcome (§5.4), not a crash.

Merge prefers Crawlee's richer fields, falls back to oEmbed's. A `_trace` dict
in `payload` records per-source success/failure so the terminal output shows
what Crawlee produced vs. oEmbed.

## Reuse (already built — do not reinvent)
- `app.scraping.fetch(url, extractor, *, engine)` + `download_to_storage` — `app/scraping/__init__.py`.
- `RawObservation` dataclass + `ComplianceTier` — `app/platforms/base.py` (fields: `platform, url, title, caption, handle, thumbnail_url, duration_seconds, published_at, payload`).
- Shared httpx client `get_client()` — `app/infra/http.py`.
- `Platform`, `HydrationSource` enums — `app/enums.py`.
- `scripts/scrape_smoke.py` — the two-extractor (http vs browser) pattern to mirror.

---

## Step 1 — `app/platforms/hydration/oembed.py`

Implement `tiktok_oembed`. Return `None` (not raise) on any miss so the ladder
falls through cleanly.

```python
"""Rung 1 of hydration. See §5.4.
- TikTok: `https://www.tiktok.com/oembed?url=...` — keyless, free, no auth.
- Meta (FB + IG): token-gated, DISPLAY-ONLY. Not implemented this pass (no creds).
"""

from __future__ import annotations

from urllib.parse import urlparse

import httpx

from app.infra.http import get_client
from app.platforms.base import RawObservation

TIKTOK_OEMBED_URL = "https://www.tiktok.com/oembed"


def _handle_from_author_url(author_url: str | None) -> str | None:
    """`https://www.tiktok.com/@someuser` -> `someuser`."""
    if not author_url:
        return None
    path = urlparse(author_url).path.strip("/")
    return path[1:] if path.startswith("@") else path or None


async def tiktok_oembed(url: str) -> RawObservation | None:
    client = get_client()
    try:
        resp = await client.get(TIKTOK_OEMBED_URL, params={"url": url})
    except httpx.HTTPError:
        return None
    if resp.status_code != 200:
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    # TikTok can return 200 with an error body; require at least a title/author.
    if not data.get("title") and not data.get("author_name"):
        return None
    return RawObservation(
        platform="tiktok",
        url=url,
        title=data.get("title"),
        caption=data.get("title"),  # TikTok's "title" IS the caption
        handle=_handle_from_author_url(data.get("author_url")) or data.get("author_name"),
        thumbnail_url=data.get("thumbnail_url"),
        duration_seconds=None,  # oEmbed doesn't expose duration
        published_at=None,
        payload={"source": "oembed", "raw": data},
    )


async def meta_oembed(url: str, platform: str) -> RawObservation | None:
    """FB/IG — token-gated. Not implemented this pass (no META creds)."""
    return None
```

**Verify against live data:** run once by hand and confirm the field names
(`title`, `author_url`, `author_name`, `thumbnail_url`) still match TikTok's
current oEmbed response before trusting the mapping.

---

## Step 2 — `app/platforms/hydration/html_fetch.py`

The Crawlee rung. Two engine-specific extractors that both read the
`__UNIVERSAL_DATA_FOR_REHYDRATION__` `<script>` tag and share one pure parser.

```python
"""Rung 2 of hydration — the Crawlee scraper. See §5.4.
Reads TikTok's embedded `__UNIVERSAL_DATA_FOR_REHYDRATION__` JSON blob.
Tries the http engine first, then the browser engine (each behind its flag).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from app.config import settings
from app.platforms.base import RawObservation
from app.scraping import fetch

_SCRIPT_SELECTOR = "script#__UNIVERSAL_DATA_FOR_REHYDRATION__"


def _parse_universal_data(raw: str | None) -> dict[str, Any]:
    """Pure: the embedded JSON text -> a flat dict of the fields we want.
    Returns {} if the blob is missing/unparseable/shaped unexpectedly (e.g. a
    block/captcha page), which the caller treats as 'scraper got nothing'."""
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    item = (
        data.get("__DEFAULT_SCOPE__", {})
        .get("webapp.video-detail", {})
        .get("itemInfo", {})
        .get("itemStruct", {})
    )
    if not item:
        return {}
    author = item.get("author", {})
    video = item.get("video", {})
    stats = item.get("stats", {})
    return {
        "caption": item.get("desc"),
        "handle": author.get("uniqueId"),
        "author_name": author.get("nickname"),
        "duration_seconds": video.get("duration"),
        "thumbnail_url": video.get("cover"),
        "video_url": video.get("playAddr") or video.get("downloadAddr"),
        "create_time": item.get("createTime"),
        "stats": {
            "play_count": stats.get("playCount"),
            "like_count": stats.get("diggCount"),
            "comment_count": stats.get("commentCount"),
            "share_count": stats.get("shareCount"),
        },
    }


async def _extract_http(context: Any) -> dict[str, Any]:
    raw = context.selector.css(f"{_SCRIPT_SELECTOR}::text").get()
    return _parse_universal_data(raw)


async def _extract_browser(context: Any) -> dict[str, Any]:
    locator = context.page.locator(_SCRIPT_SELECTOR)
    raw = await locator.text_content() if await locator.count() else None
    return _parse_universal_data(raw)


def _to_observation(url: str, parsed: dict[str, Any], engine: str) -> RawObservation:
    published_at = None
    ct = parsed.get("create_time")
    if ct:
        try:
            published_at = datetime.fromtimestamp(int(ct), tz=timezone.utc).isoformat()
        except (ValueError, TypeError, OSError):
            published_at = None
    return RawObservation(
        platform="tiktok",
        url=url,
        title=parsed.get("caption"),
        caption=parsed.get("caption"),
        handle=parsed.get("handle"),
        thumbnail_url=parsed.get("thumbnail_url"),
        duration_seconds=parsed.get("duration_seconds"),
        published_at=published_at,
        payload={
            "source": f"scraper_{engine}",
            "author_name": parsed.get("author_name"),
            "video_url": parsed.get("video_url"),
            "stats": parsed.get("stats"),
        },
    )


def _engines_to_try() -> list[str]:
    engines: list[str] = []
    if settings.enable_html_fetch:
        engines.append("http")
    if settings.enable_browser_scraping:
        engines.append("browser")
    return engines


async def fetch_and_parse(url: str, platform: str) -> RawObservation | None:
    if platform != "tiktok":
        return None  # only TikTok this pass
    for engine in _engines_to_try():
        extractor = _extract_http if engine == "http" else _extract_browser
        result = await fetch(url, extractor, engine=engine)  # type: ignore[arg-type]
        if result.ok and result.data:
            return _to_observation(url, result.data, engine)
    return None
```

**Note:** the JSON path (`webapp.video-detail → itemInfo → itemStruct`) is the
part most likely to drift as TikTok changes its page — verify it against a real
fetched page and adjust `_parse_universal_data` if needed. Everything else is stable.

---

## Step 3 — `app/platforms/tiktok.py`

Orchestrate the ladder: oEmbed + scraper, merge, trace, thin fallback.

```python
"""TikTok adapter. Hydration ladder: keyless oEmbed (baseline) + Crawlee
scraper (rich data) merged into one RawObservation; thin if both miss. §5.4."""

from __future__ import annotations

from typing import Any

from app.enums import HydrationSource
from app.platforms.base import ComplianceTier, RawObservation
from app.platforms.hydration.html_fetch import fetch_and_parse
from app.platforms.hydration.oembed import tiktok_oembed

compliance_tier = ComplianceTier.LOW


def _merge(
    url: str,
    oembed: RawObservation | None,
    scraped: RawObservation | None,
    trace: dict[str, str],
) -> RawObservation:
    if oembed is None and scraped is None:
        return RawObservation(
            platform="tiktok",
            url=url,
            payload={
                "_trace": trace,
                "hydration_source": HydrationSource.NONE.value,
                "evidence_hints": "thin",
            },
        )

    primary = scraped or oembed
    fallback = oembed if scraped else None
    assert primary is not None

    def pick(field: str) -> Any:
        value = getattr(primary, field)
        if value is None and fallback is not None:
            value = getattr(fallback, field)
        return value

    source = HydrationSource.HTML_FETCH if scraped else HydrationSource.OEMBED
    payload: dict[str, Any] = {"_trace": trace, "hydration_source": source.value}
    if scraped and scraped.payload:
        payload.update({k: v for k, v in scraped.payload.items() if k != "source"})
    if oembed and oembed.payload:
        payload["oembed_raw"] = oembed.payload.get("raw")

    return RawObservation(
        platform="tiktok",
        url=url,
        title=pick("title"),
        caption=pick("caption"),
        handle=pick("handle"),
        thumbnail_url=pick("thumbnail_url"),
        duration_seconds=pick("duration_seconds"),
        published_at=pick("published_at"),
        payload=payload,
    )


async def hydrate(url: str) -> RawObservation:
    oembed = await tiktok_oembed(url)
    scraped = await fetch_and_parse(url, "tiktok")
    trace = {
        "oembed": "ok" if oembed else "no_data",
        "scraper": (scraped.payload or {}).get("source", "no_data")
        if scraped
        else "no_data_or_blocked",
    }
    return _merge(url, oembed, scraped, trace)
```

---

## Step 4 — `app/platforms/detect.py` (new)

URL → platform, plus the dispatcher the script calls.

```python
"""Route a URL to its platform adapter. TikTok only this pass."""

from __future__ import annotations

from urllib.parse import urlparse

from app.enums import Platform
from app.platforms.base import RawObservation

_SUFFIX_PLATFORM: dict[str, Platform] = {
    "tiktok.com": Platform.TIKTOK,
    "instagram.com": Platform.INSTAGRAM,
    "facebook.com": Platform.FACEBOOK,
    "fb.watch": Platform.FACEBOOK,
}


class UnknownPlatform(ValueError):
    pass


def detect_platform(url: str) -> Platform:
    host = (urlparse(url).netloc or "").lower()
    for suffix, platform in _SUFFIX_PLATFORM.items():
        if host == suffix or host.endswith("." + suffix):
            return platform
    raise UnknownPlatform(f"unsupported platform for URL: {url!r}")


async def hydrate(url: str) -> RawObservation:
    platform = detect_platform(url)
    if platform is Platform.TIKTOK:
        from app.platforms import tiktok

        return await tiktok.hydrate(url)
    raise NotImplementedError(
        f"{platform.value} hydration not implemented yet (TikTok only this pass)"
    )
```

---

## Step 5 — `scripts/hydrate_url.py` (new)

```python
#!/usr/bin/env python3
"""Hydrate a real social-media URL from the terminal and print what we learned.

    uv run python scripts/hydrate_url.py <url>
    uv run python scripts/hydrate_url.py <url> --download   # best-effort video pull

See Docs/Plans/02-tiktok-hydration.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict

from app.platforms.detect import UnknownPlatform, hydrate


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="social-media video URL (TikTok supported)")
    parser.add_argument(
        "--download",
        action="store_true",
        help="if a video URL was scraped, stream it to object storage (needs MinIO)",
    )
    args = parser.parse_args()

    try:
        obs = asyncio.run(hydrate(args.url))
    except (UnknownPlatform, NotImplementedError) as exc:
        print(f"error: {exc}")
        return 2

    print(json.dumps(asdict(obs), indent=2, default=str, ensure_ascii=False))

    if args.download:
        video_url = (obs.payload or {}).get("video_url")
        if not video_url:
            print("\n--download: no video URL was scraped (oEmbed alone can't provide it).")
            return 0
        from app.scraping import download_to_storage

        key = f"tiktok/{obs.url.rstrip('/').split('/')[-1]}.mp4"
        n = asyncio.run(download_to_storage(video_url, key))
        print(f"\ndownloaded {n} bytes -> tmp/{key}")

    return 0 if obs.payload and obs.payload.get("evidence_hints") != "thin" else 1


if __name__ == "__main__":
    sys.exit(main())
```

---

## Step 6 — `tests/test_adapters/test_tiktok.py` (replace the skip stub)

```python
"""Contract tests for the TikTok adapter. See Docs/Plans/02-tiktok-hydration.md."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from app.enums import Platform
from app.platforms.detect import detect_platform
from app.platforms.hydration.html_fetch import _parse_universal_data
from app.platforms.hydration.oembed import tiktok_oembed

# --- trimmed but realistically-shaped __UNIVERSAL_DATA_FOR_REHYDRATION__ ---
_UNIVERSAL = json.dumps(
    {
        "__DEFAULT_SCOPE__": {
            "webapp.video-detail": {
                "itemInfo": {
                    "itemStruct": {
                        "id": "123",
                        "desc": "a cabin in the woods #build",
                        "createTime": "1700000000",
                        "author": {"uniqueId": "marcusbuilds", "nickname": "Marcus Builds"},
                        "video": {"duration": 42, "cover": "https://cdn/cover.jpg",
                                   "playAddr": "https://cdn/play.mp4"},
                        "stats": {"playCount": 1000, "diggCount": 50,
                                   "commentCount": 3, "shareCount": 7},
                    }
                }
            }
        }
    }
)

_OEMBED = {
    "title": "a cabin in the woods",
    "author_name": "Marcus Builds",
    "author_url": "https://www.tiktok.com/@marcusbuilds",
    "thumbnail_url": "https://cdn/thumb.jpg",
}


def test_detect_platform_tiktok() -> None:
    assert detect_platform("https://www.tiktok.com/@u/video/123") is Platform.TIKTOK


def test_parse_universal_data_maps_core_fields() -> None:
    parsed = _parse_universal_data(_UNIVERSAL)
    assert parsed["caption"] == "a cabin in the woods #build"
    assert parsed["handle"] == "marcusbuilds"
    assert parsed["duration_seconds"] == 42
    assert parsed["video_url"] == "https://cdn/play.mp4"
    assert parsed["stats"]["play_count"] == 1000


def test_parse_universal_data_handles_garbage() -> None:
    assert _parse_universal_data(None) == {}
    assert _parse_universal_data("<html>blocked</html>") == {}


@respx.mock
async def test_tiktok_oembed_maps_fields() -> None:
    respx.get("https://www.tiktok.com/oembed").mock(
        return_value=httpx.Response(200, json=_OEMBED)
    )
    obs = await tiktok_oembed("https://www.tiktok.com/@marcusbuilds/video/123")
    assert obs is not None
    assert obs.title == "a cabin in the woods"
    assert obs.handle == "marcusbuilds"
    assert obs.thumbnail_url == "https://cdn/thumb.jpg"


@respx.mock
async def test_tiktok_oembed_returns_none_on_error_body() -> None:
    respx.get("https://www.tiktok.com/oembed").mock(return_value=httpx.Response(200, json={}))
    assert await tiktok_oembed("https://www.tiktok.com/@u/video/1") is None


@pytest.mark.network
async def test_hydrate_real_tiktok_url() -> None:
    """Real network — deselected by default. Asserts we get *some* baseline."""
    from app.platforms import tiktok

    url = "https://www.tiktok.com/@tiktok/video/7106594312292453675"  # replace w/ a live URL
    obs = await tiktok.hydrate(url)
    assert obs.payload is not None
    assert obs.payload.get("evidence_hints") != "thin"  # oEmbed alone should carry it
```

Importing private helpers (`_parse_universal_data`) in tests is intentional and
fine — they're the pure, most-important-to-pin logic.

---

## Step 7 — Docs (owner conventions)

- Flip this plan's status to 🟢 Done in [README.md](README.md).
- Add `Docs/Completed/03-tiktok-hydration.md` (plain language: what it is, why,
  how the oEmbed+Crawlee ladder works, what's included, what's not — Instagram/
  Facebook/DB-wiring — where to look, how it was verified) + its index row.

## Out of scope
- Instagram / Facebook adapters (next plan).
- API / worker / DB wiring — standalone terminal feature only.
- Proxy / anti-block escalation if Crawlee is blocked from this host (oEmbed
  carries the baseline; proxies are a later step).
- Short-URL (`vm.tiktok.com`) redirect resolution — assume canonical URLs for now.

## Verification
1. `uv run ruff check app scripts tests` and `uv run mypy app` clean.
2. `uv run pytest` (network deselected) green — the unit tests prove the
   JSON/oEmbed→`RawObservation` mapping with no network.
3. **The demo:** `uv run python scripts/hydrate_url.py <real-tiktok-url>`
   prints a populated `RawObservation` + a `_trace` showing which source gave
   what. Good run → Crawlee's rich fields (caption, duration, stats,
   video_url); at minimum → oEmbed baseline (title, author, thumbnail).
4. `uv run pytest -m network tests/test_adapters/test_tiktok.py` hydrates a live
   URL for real.
5. **Optional:** with MinIO up (`docker compose up -d minio`) and the bucket
   created, `... --download` streams a real TikTok video into object storage
   and prints the byte count.
