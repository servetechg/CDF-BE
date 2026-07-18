"""Instagram adapter. Hashtag search is capped at 30 unique hashtags / 7 days
/ account; no general keyword search exists. Discovery relies on Google
dorking (§5.1). Hydration: Meta oEmbed (token-gated, display-only) -> HTML
fetch -> yt-dlp -> thin (§5.4).
"""

from __future__ import annotations

from app.platforms.base import ComplianceTier, RawObservation

compliance_tier = ComplianceTier.LOW


async def hydrate(url: str) -> RawObservation:
    raise NotImplementedError
