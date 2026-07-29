"""Redis JSON cache. See §4.5 — `SIGNAL_CACHE_TTL_SECONDS`.

This is what makes a media-triggered re-score nearly free: the source
signals computed at the original analysis are still warm. Docs/Plans/08 also
uses it to cache Gemini-generated search queries per source video, so
re-running the same video costs zero LLM quota.

**Cache failures are never fatal.** A dead or unreachable Redis degrades to
"recompute it" (a cache miss), never to an exception — nothing in the
pipeline should fail because an optimisation is unavailable.
"""

from __future__ import annotations

import json
from typing import Any

import redis.asyncio as aioredis

from app.config import settings
from app.infra.logging import get_logger

log = get_logger(__name__)

_client: aioredis.Redis | None = None


def get_redis() -> aioredis.Redis:
    """Lazy module-level client, mirroring `infra/http.py`'s pattern — one
    connection pool per process, created on first use."""
    global _client
    if _client is None:
        _client = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _client


async def get_json(key: str) -> dict[str, Any] | None:
    """Returns the cached object, or `None` on a miss OR any Redis failure."""
    try:
        raw = await get_redis().get(key)
    except Exception as exc:
        log.warning("cache.get.fail", cache_key=key, error=f"{type(exc).__name__}: {exc}"[:200])
        return None
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError as exc:
        log.warning("cache.get.corrupt", cache_key=key, error=str(exc)[:200])
        return None
    return value if isinstance(value, dict) else None


async def set_json(
    key: str, value: dict[str, Any], ttl_seconds: int = settings.signal_cache_ttl_seconds
) -> None:
    """Best-effort write — a failure here is logged and swallowed."""
    try:
        await get_redis().set(key, json.dumps(value), ex=ttl_seconds)
    except Exception as exc:
        log.warning("cache.set.fail", cache_key=key, error=f"{type(exc).__name__}: {exc}"[:200])
