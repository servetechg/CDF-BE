"""Redis 24h source-signal cache. See §4.5 — `SIGNAL_CACHE_TTL_SECONDS`.

This is what makes a media-triggered re-score nearly free: the source
signals computed at the original analysis are still warm.
"""

from __future__ import annotations

from app.config import settings


async def get_json(key: str) -> dict | None:
    raise NotImplementedError


async def set_json(
    key: str, value: dict, ttl_seconds: int = settings.signal_cache_ttl_seconds
) -> None:
    raise NotImplementedError
