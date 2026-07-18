"""TikTok adapter. Display API only returns the authenticated user's own
videos; Research API bans commercial use. Discovery relies on Google dorking
(§5.1). Hydration: keyless oEmbed (the single best hydration path in the
system) -> HTML fetch (fragile, ML bot detection) -> yt-dlp -> thin (§5.4).
"""

from __future__ import annotations

from app.platforms.base import ComplianceTier, RawObservation

compliance_tier = ComplianceTier.LOW


async def hydrate(url: str) -> RawObservation:
    raise NotImplementedError
