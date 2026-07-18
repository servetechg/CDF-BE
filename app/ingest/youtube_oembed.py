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
    """Returns `{"title", "author_name", "thumbnail_url"}` or `None` (never
    raises) on any miss — private/deleted video, or a transient failure."""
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
