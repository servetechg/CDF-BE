"""Contract tests for YouTube's oEmbed. See
Docs/Plans/03-search-and-hydrate-pipeline.md.
"""

from __future__ import annotations

import httpx
import respx
from app.ingest.youtube_oembed import youtube_oembed


@respx.mock
async def test_youtube_oembed_maps_fields() -> None:
    respx.get("https://www.youtube.com/oembed").mock(
        return_value=httpx.Response(
            200,
            json={
                "title": "a cabin in the woods",
                "author_name": "Marcus Builds",
                "thumbnail_url": "https://i.ytimg.com/x.jpg",
            },
        )
    )
    data = await youtube_oembed("https://www.youtube.com/watch?v=abc123")
    assert data == {
        "title": "a cabin in the woods",
        "author_name": "Marcus Builds",
        "thumbnail_url": "https://i.ytimg.com/x.jpg",
    }


@respx.mock
async def test_youtube_oembed_returns_none_on_error_body() -> None:
    respx.get("https://www.youtube.com/oembed").mock(return_value=httpx.Response(200, json={}))
    assert await youtube_oembed("https://www.youtube.com/watch?v=missing") is None


@respx.mock
async def test_youtube_oembed_returns_none_on_404() -> None:
    respx.get("https://www.youtube.com/oembed").mock(return_value=httpx.Response(404))
    assert await youtube_oembed("https://www.youtube.com/watch?v=private") is None
