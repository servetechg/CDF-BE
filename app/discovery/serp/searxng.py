"""Self-hosted SearXNG backend. Unlimited — you only pay for the server.
Aggregates 70+ engines and carries the bulk of search volume. Quality varies,
and upstream engines CAPTCHA datacenter IPs, so hosting location matters. The
workhorse (§5.3). Requires `search.formats: [html, json]` in `settings.yml`.
"""

from __future__ import annotations

from app.discovery.serp.base import SerpResult


async def search(query: str, num: int = 10) -> list[SerpResult]:
    raise NotImplementedError
