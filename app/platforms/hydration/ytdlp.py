"""Rung 3 of hydration. See §5.4 and §9.

`yt-dlp --dump-json --skip-download` — metadata only, never downloading.
Behind `ENABLE_YTDLP`, DEFAULT OFF: it breaches platform ToS even for
metadata. The TikTok extractor is the most breakage-prone of the three rungs.
"""

from __future__ import annotations

from app.platforms.base import RawObservation


async def dump_json(url: str) -> RawObservation:
    raise NotImplementedError
