"""Self-hosted SearXNG backend. Unlimited — you only pay for the server.
Aggregates 70+ engines and carries the bulk of search volume. Quality varies,
and upstream engines CAPTCHA datacenter IPs, so hosting location matters. The
workhorse (§5.3). Requires `search.formats: [html, json]` in `settings.yml`.
See Docs/Plans/03-search-and-hydrate-pipeline.md.
"""

from __future__ import annotations

import httpx

from app.config import settings
from app.discovery.serp.base import SerpResult
from app.infra.http import get_client


async def search(query: str, num: int = 10) -> list[SerpResult]:
    client = get_client()
    try:
        resp = await client.get(
            f"{settings.searxng_url.rstrip('/')}/search",
            params={"q": query, "format": "json"},
        )
    except httpx.HTTPError:
        return []
    if resp.status_code != 200:
        return []
    try:
        data = resp.json()
    except ValueError:
        return []
    results = data.get("results", [])[:num]
    return [
        SerpResult(url=r["url"], title=r.get("title"), snippet=r.get("content"))
        for r in results
        if r.get("url")
    ]
