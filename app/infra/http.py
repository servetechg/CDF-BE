"""Shared `httpx.AsyncClient` + tenacity retries. Every outbound call in
`platforms/` and `discovery/serp/` goes through this client, not a fresh one —
so connection pooling and retry policy are consistent everywhere.
"""

from __future__ import annotations

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=10.0, follow_redirects=False)
    return _client


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
async def get_with_retry(url: str, **kwargs) -> httpx.Response:
    response = await get_client().get(url, **kwargs)
    response.raise_for_status()
    return response
