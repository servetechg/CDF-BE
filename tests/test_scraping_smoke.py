"""Smoke tests for app/scraping/. Hit the real network, so they're tagged
`network` and deselected by default (`addopts = "... -m 'not network'"` in
pyproject.toml). Run explicitly with `uv run pytest -m network`.

See Docs/Plans/01-scraping-crawlee.md, Step 4.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.config import settings
from app.scraping import fetch
from app.scraping.engine import build_browser_crawler
from app.scraping.errors import ScrapeFailed

SMOKE_URL = "https://example.com"


async def _extract_title_http(context: Any) -> dict[str, str]:
    title = context.selector.xpath("//title/text()").get() or ""
    return {"title": title.strip()}


async def _extract_title_browser(context: Any) -> dict[str, str]:
    title = await context.page.title()
    return {"title": title.strip()}


@pytest.mark.network
async def test_http_engine_scrapes_a_real_page() -> None:
    result = await fetch(SMOKE_URL, _extract_title_http, engine="http")
    assert result.ok
    assert result.engine == "http"
    assert result.data.get("title")


@pytest.mark.network
@pytest.mark.skipif(
    not settings.enable_browser_scraping,
    reason="ENABLE_BROWSER_SCRAPING is false — the HIGH-risk tier is opt-in",
)
async def test_browser_engine_scrapes_a_real_page() -> None:
    try:
        build_browser_crawler()
    except Exception as exc:
        pytest.skip(f"browser engine unavailable in this environment: {exc}")

    result = await fetch(SMOKE_URL, _extract_title_browser, engine="browser")
    assert result.ok
    assert result.engine == "browser"
    assert result.data.get("title")


async def test_browser_engine_gate_holds_when_flag_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """No network involved: the flag check happens before any crawler runs."""
    monkeypatch.setattr(settings, "enable_browser_scraping", False)
    result = await fetch(SMOKE_URL, _extract_title_browser, engine="browser")
    assert not result.ok
    assert isinstance(result.error, str)
    assert "ENABLE_BROWSER_SCRAPING" in result.error


def test_build_browser_crawler_raises_scrape_failed_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "enable_browser_scraping", False)
    with pytest.raises(ScrapeFailed):
        build_browser_crawler()
