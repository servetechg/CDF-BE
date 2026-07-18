"""Per-job + per-day search/quota budgets, backed by Redis.

`discovery.serp.rotation.Budget` is the SERP-specific view over this;
`ingest.youtube_meta`'s daily unit counter (`quota:youtube:YYYYMMDD`) is
another. This module holds the shared Redis key conventions and TTL logic.
"""

from __future__ import annotations


async def get_counter(key: str) -> int:
    raise NotImplementedError


async def increment(key: str, by: int, ttl_seconds: int | None = None) -> int:
    raise NotImplementedError
