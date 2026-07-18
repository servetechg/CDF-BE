"""Rung 2 of hydration. See §5.4.

One GET, real user-agent, no login, no session, no scrolling, no proxy pool.
Parses the JSON blob the page embeds (TikTok's
`__UNIVERSAL_DATA_FOR_REHYDRATION__`, Meta's inline JSON). MEDIUM ToS risk,
gated behind `ENABLE_HTML_FETCH`. Fragile — TikTok's bot detection is
ML-based and this breaks regularly.
"""

from __future__ import annotations

from app.platforms.base import RawObservation


async def fetch_and_parse(url: str, platform: str) -> RawObservation:
    raise NotImplementedError
