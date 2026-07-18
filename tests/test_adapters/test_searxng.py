"""Contract tests for the SearXNG SERP backend. See
Docs/Plans/03-search-and-hydrate-pipeline.md.
"""

from __future__ import annotations

import httpx
import respx
from app.discovery.serp.searxng import search


@respx.mock
async def test_searxng_search_maps_results() -> None:
    respx.get("http://localhost:8888/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://tiktok.com/@u/video/1", "title": "t", "content": "c"}
                ]
            },
        )
    )
    results = await search("site:tiktok.com test")
    assert len(results) == 1
    assert results[0].url == "https://tiktok.com/@u/video/1"
    assert results[0].title == "t"
    assert results[0].snippet == "c"


@respx.mock
async def test_searxng_search_respects_num_cap() -> None:
    respx.get("http://localhost:8888/search").mock(
        return_value=httpx.Response(
            200,
            json={"results": [{"url": f"https://tiktok.com/@u/video/{i}"} for i in range(5)]},
        )
    )
    results = await search("test", num=2)
    assert len(results) == 2


@respx.mock
async def test_searxng_search_returns_empty_on_failure() -> None:
    respx.get("http://localhost:8888/search").mock(return_value=httpx.Response(500))
    assert await search("test") == []
