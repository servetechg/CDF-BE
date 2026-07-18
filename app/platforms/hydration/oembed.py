"""Rung 1 of hydration. See §5.4.

- TikTok: `https://www.tiktok.com/oembed?url=...` — keyless, free, no auth.
- Meta (FB + IG): `graph.facebook.com/v{ver}/oembed_video | oembed_post |
  instagram_oembed`, needs `{app-id}|{client-token}` (`META_APP_ID`,
  `META_CLIENT_TOKEN`). Meta's terms say this data is DISPLAY-ONLY — show it
  and compare against it, never repackage it as a data product.
"""

from __future__ import annotations

from app.platforms.base import RawObservation


async def tiktok_oembed(url: str) -> RawObservation:
    raise NotImplementedError


async def meta_oembed(url: str, platform: str) -> RawObservation:
    """`platform` is `"facebook"` or `"instagram"`."""
    raise NotImplementedError
