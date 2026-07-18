"""Facebook adapter. No public keyword search exists (Graph Search killed
2019); discovery relies entirely on Google dorking (§5.1). Hydration walks
oEmbed (token-gated, display-only) -> HTML fetch -> yt-dlp -> thin (§5.4).
"""

from __future__ import annotations

from app.platforms.base import ComplianceTier, RawObservation

compliance_tier = ComplianceTier.LOW


async def hydrate(url: str) -> RawObservation:
    raise NotImplementedError
