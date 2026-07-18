"""Route a URL to its platform adapter. TikTok only this pass — see
Docs/Plans/02-tiktok-hydration.md.
"""

from __future__ import annotations

from urllib.parse import urlparse

from app.enums import Platform
from app.platforms.base import RawObservation

_SUFFIX_PLATFORM: dict[str, Platform] = {
    "tiktok.com": Platform.TIKTOK,
    "instagram.com": Platform.INSTAGRAM,
    "facebook.com": Platform.FACEBOOK,
    "fb.watch": Platform.FACEBOOK,
}


class UnknownPlatform(ValueError):
    pass


def detect_platform(url: str) -> Platform:
    host = (urlparse(url).netloc or "").lower()
    for suffix, platform in _SUFFIX_PLATFORM.items():
        if host == suffix or host.endswith("." + suffix):
            return platform
    raise UnknownPlatform(f"unsupported platform for URL: {url!r}")


async def hydrate(url: str) -> RawObservation:
    platform = detect_platform(url)
    if platform is Platform.TIKTOK:
        from app.platforms import tiktok

        return await tiktok.hydrate(url)
    raise NotImplementedError(
        f"{platform.value} hydration not implemented yet (TikTok only this pass)"
    )
