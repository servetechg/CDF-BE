"""YouTube's own keyless oEmbed endpoint. Zero-setup alternative to the
official Data API (`youtube_meta.py`, still a stub) — enough to build a
search query (title + channel name) without YOUTUBE_API_KEY or Redis quota
tracking. See Docs/Plans/03-search-and-hydrate-pipeline.md.
"""

from __future__ import annotations

import httpx

from app.infra.http import get_client
from app.infra.logging import get_logger

YOUTUBE_OEMBED_URL = "https://www.youtube.com/oembed"

log = get_logger(__name__)


async def youtube_oembed(url: str) -> dict | None:
    """Returns `{"title", "author_name", "thumbnail_url"}` or `None` (never
    raises) on any miss — private/deleted video, or a transient failure."""
    log.info("youtube.oembed.start", url=url)
    client = get_client()
    try:
        resp = await client.get(YOUTUBE_OEMBED_URL, params={"url": url, "format": "json"})
    except httpx.HTTPError as exc:
        log.warning("youtube.oembed.fail", url=url, error=str(exc))
        return None
    if resp.status_code != 200:
        log.warning("youtube.oembed.fail", url=url, status_code=resp.status_code)
        return None
    try:
        data = resp.json()
    except ValueError as exc:
        log.warning("youtube.oembed.fail", url=url, error=f"invalid json: {exc}")
        return None
    if not data.get("title"):
        log.warning("youtube.oembed.fail", url=url, error="no title in response")
        return None
    log.info("youtube.oembed.ok", url=url, title=data.get("title"))
    return {
        "title": data.get("title"),
        "author_name": data.get("author_name"),
        "thumbnail_url": data.get("thumbnail_url"),
    }
