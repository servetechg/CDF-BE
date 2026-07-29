"""Contract tests for the SearXNG SERP backend. See
Docs/Plans/03-search-and-hydrate-pipeline.md and Docs/Plans/09 (pagination).
"""

from __future__ import annotations

import httpx
import pytest
import respx
from app.config import settings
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


@pytest.fixture(autouse=True)
def _no_page_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """The politeness delay between pages is real behavior worth keeping in
    production but must not slow down the test suite."""
    monkeypatch.setattr(settings, "serp_page_delay_seconds", 0.0)


@respx.mock
async def test_searxng_search_pages_until_target() -> None:
    """`pageno` increments and results accumulate across pages until `num`
    is reached (Docs/Plans/09 — this is what makes ~100 results/query
    possible; SearXNG has no per-request size knob)."""

    def responder(request: httpx.Request) -> httpx.Response:
        pageno = int(request.url.params["pageno"])
        start = (pageno - 1) * 5
        results = [{"url": f"https://tiktok.com/@u/video/{start + i}"} for i in range(5)]
        return httpx.Response(200, json={"results": results})

    respx.get("http://localhost:8888/search").mock(side_effect=responder)
    results = await search("test", num=12, max_pages=5)
    assert len(results) == 12
    assert {r.page for r in results} == {1, 2, 3}
    assert [r.rank for r in results] == list(range(1, 13))


@respx.mock
async def test_searxng_search_stops_after_consecutive_duplicate_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two consecutive all-duplicate/empty pages stop pagination early rather
    than burning through `max_pages` for nothing — `serp_stop_after_empty_pages`."""
    monkeypatch.setattr(settings, "serp_stop_after_empty_pages", 2)
    calls: list[int] = []

    def responder(request: httpx.Request) -> httpx.Response:
        pageno = int(request.url.params["pageno"])
        calls.append(pageno)
        if pageno == 1:
            return httpx.Response(
                200, json={"results": [{"url": "https://tiktok.com/@u/video/1"}]}
            )
        return httpx.Response(200, json={"results": []})

    respx.get("http://localhost:8888/search").mock(side_effect=responder)
    results = await search("test", num=100, max_pages=10)
    assert len(results) == 1
    assert calls == [1, 2, 3]  # page1 hit, page2 empty (streak=1), page3 empty (streak=2) -> stop


@respx.mock
async def test_searxng_search_survives_error_mid_pagination() -> None:
    """A transient HTTP error on one page must not raise or abort the whole
    query — it just contributes zero results for that page and pagination
    continues (`_fetch_page` never raises)."""

    def responder(request: httpx.Request) -> httpx.Response:
        pageno = int(request.url.params["pageno"])
        if pageno == 2:
            return httpx.Response(500)
        return httpx.Response(
            200, json={"results": [{"url": f"https://tiktok.com/@u/video/{pageno}"}]}
        )

    respx.get("http://localhost:8888/search").mock(side_effect=responder)
    results = await search("test", num=3, max_pages=3)
    assert len(results) == 2
    assert {r.page for r in results} == {1, 3}
