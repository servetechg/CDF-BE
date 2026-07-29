"""Rung 1 of hydration. See §5.4.

- TikTok: `https://www.tiktok.com/oembed?url=...` — keyless, free, no auth.
- Meta (FB + IG): `graph.facebook.com/v{ver}/oembed_video | oembed_post |
  instagram_oembed`, requiring an `{app-id}|{client-token}` token and a
  registered Meta app. **Rule:** Meta's terms say oEmbed data is
  display-only. We may show it and compare against it; we may not repackage
  it as a data product. Not implemented this pass — no META credentials
  (Docs/Plans/02-tiktok-hydration.md).
"""

from __future__ import annotations

from urllib.parse import urlparse

import httpx

from app.infra.http import get_client
from app.infra.logging import get_logger
from app.platforms.base import RawObservation

TIKTOK_OEMBED_URL = "https://www.tiktok.com/oembed"

log = get_logger(__name__)


def _handle_from_author_url(author_url: str | None) -> str | None:
    """`https://www.tiktok.com/@someuser` -> `someuser`."""
    if not author_url:
        return None
    path = urlparse(author_url).path.strip("/")
    return path[1:] if path.startswith("@") else path or None


async def tiktok_oembed(url: str) -> RawObservation | None:
    """Returns `None` (never raises) on any miss so the hydration ladder in
    `platforms/tiktok.py` can fall through to the scraper cleanly."""
    client = get_client()
    try:
        resp = await client.get(TIKTOK_OEMBED_URL, params={"url": url})
    except httpx.HTTPError as exc:
        log.warning("hydrate.oembed.miss", url=url, error=str(exc))
        return None
    if resp.status_code != 200:
        log.warning("hydrate.oembed.miss", url=url, status_code=resp.status_code)
        return None
    try:
        data = resp.json()
    except ValueError as exc:
        log.warning("hydrate.oembed.miss", url=url, error=f"invalid json: {exc}")
        return None
    # TikTok can return 200 with an error body; require at least a title/author.
    if not data.get("title") and not data.get("author_name"):
        log.warning("hydrate.oembed.miss", url=url, error="empty oembed body")
        return None
    log.info("hydrate.oembed.ok", url=url, title=data.get("title"))
    return RawObservation(
        platform="tiktok",
        url=url,
        title=data.get("title"),
        caption=data.get("title"),  # TikTok's "title" IS the caption
        handle=_handle_from_author_url(data.get("author_url")) or data.get("author_name"),
        thumbnail_url=data.get("thumbnail_url"),
        duration_seconds=None,  # oEmbed doesn't expose duration
        published_at=None,
        payload={"source": "oembed", "raw": data},
    )


async def meta_oembed(url: str, platform: str) -> RawObservation | None:
    """`platform` is `"facebook"` or `"instagram"`. Not implemented this
    pass — needs `META_APP_ID` / `META_CLIENT_TOKEN`, which we don't have."""
    return None
