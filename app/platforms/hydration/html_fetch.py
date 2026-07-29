"""Rung 2 of hydration — the Crawlee scraper. See §5.4.

One GET (or, flag-gated, one real browser visit) of the public page, parsing
the JSON blob TikTok embeds in the page: `__UNIVERSAL_DATA_FOR_REHYDRATION__`.
Tries the `http` engine first (behind `ENABLE_HTML_FETCH`, MEDIUM ToS risk),
then the `browser` engine (behind `ENABLE_BROWSER_SCRAPING`, HIGH risk per
§9). Fragile — TikTok's bot detection is ML-based and the page shape breaks
regularly; `_parse_universal_data` returning `{}` is treated as "the scraper
got nothing," not an error, so the ladder in `platforms/tiktok.py` can fall
back to oEmbed.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from app.config import settings
from app.infra.logging import get_logger
from app.platforms.base import RawObservation
from app.scraping import fetch
from app.scraping.models import Engine

_SCRIPT_SELECTOR = "script#__UNIVERSAL_DATA_FOR_REHYDRATION__"

log = get_logger(__name__)


def _parse_universal_data(raw: str | None) -> dict[str, Any]:
    """Pure: the embedded JSON text -> a flat dict of the fields we want.
    Returns `{}` if the blob is missing/unparseable/shaped unexpectedly (e.g.
    a block/captcha page instead of the real video page)."""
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


async def _dom_video_src(context: Any) -> str | None:
    """Fallback when the JSON blob doesn't yield a `video_url`: read the
    real `<video>` element's resolved source directly off the rendered page.
    This is the browser telling us exactly what it's actually playing —
    more robust than parsing one specific, unstable JSON path. Not a
    guarantee: TikTok may only populate a real `src`/`currentSrc` once
    playback actually starts, which can depend on autoplay policy or
    scroll-into-view. See Docs/Plans/03-search-and-hydrate-pipeline.md.

    Rejects `blob:`/`data:` sources: TikTok's player often uses MediaSource
    Extensions, in which case `currentSrc` resolves to a `blob:` reference
    that only exists inside that one live browser tab — it is NOT a
    fetchable URL over plain HTTP, and reporting it as `video_url` would be
    worse than reporting nothing (a caller trying to download it would fail
    confusingly instead of knowing cleanly that no direct URL was found).
    """
    try:
        src = await context.page.evaluate(
            "() => { const v = document.querySelector('video'); "
            "return v ? (v.currentSrc || v.src || null) : null; }"
        )
    except Exception:  # page/context gone, evaluate failed — treat as a miss
        return None
    if not src or src.startswith(("blob:", "data:")):
        return None
    return src


async def _extract_browser(context: Any) -> dict[str, Any]:
    """TikTok injects this script tag as part of client-side hydration, which
    can lag slightly behind page navigation — grabbing it immediately can
    race ahead of that and see an empty DOM. Wait briefly for it; a timeout
    means the page never hydrated it (blocked/challenge page), which is the
    same "scraper got nothing" outcome as any other miss here."""
    try:
        await context.page.wait_for_selector(_SCRIPT_SELECTOR, timeout=5000)
    except Exception:  # Playwright's TimeoutError, reported as a miss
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


def _to_observation(url: str, parsed: dict[str, Any], engine: str) -> RawObservation:
    published_at = None
    ct = parsed.get("create_time")
    if ct:
        try:
            published_at = datetime.fromtimestamp(int(ct), tz=UTC).isoformat()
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


def _engines_to_try() -> list[Engine]:
    engines: list[Engine] = []
    if settings.enable_html_fetch:
        engines.append("http")
    if settings.enable_browser_scraping:
        engines.append("browser")
    return engines


async def fetch_and_parse(url: str, platform: str) -> RawObservation | None:
    if platform != "tiktok":
        return None  # only TikTok this pass
    engines = _engines_to_try()
    for engine in engines:
        extractor = _extract_http if engine == "http" else _extract_browser
        result = await fetch(url, extractor, engine=engine)
        if result.ok and result.data:
            log.info("hydrate.scraper.ok", url=url, engine=engine)
            return _to_observation(url, result.data, engine)
        log.warning("hydrate.scraper.blocked", url=url, engine=engine, error=result.error)
    if not engines:
        log.info("hydrate.scraper.skipped", url=url, reason="no engines enabled")
    return None
