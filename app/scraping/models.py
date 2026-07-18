"""The public shapes of the scraping module. See Docs/Plans/01-scraping-crawlee.md.

`Extractor` takes `Any` rather than a specific crawlee context type because the
two engines hand the caller different context classes (`ParselCrawlingContext`
vs. `PlaywrightCrawlingContext`) — callers write one extractor per engine and
pick the matching one, same as they pick the engine.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

Engine = Literal["http", "browser"]

# (crawlee crawling context) -> the dict the caller wants pulled out of the page
Extractor = Callable[[Any], Awaitable[dict[str, Any]]]


@dataclass
class ScrapeResult:
    """What `scraper.fetch()` / `fetch_many()` hand back — a typed envelope
    around the extractor's output, never a bare crawlee object."""

    url: str
    ok: bool
    engine: Engine
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
