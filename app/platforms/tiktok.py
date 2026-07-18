"""TikTok adapter. Discovery relies entirely on Google dorking (§5.1) since
Display API only returns the authenticated user's own videos and Research API
bans commercial use. Hydration merges two sources into one `RawObservation`:

  - oEmbed (`hydration/oembed.py`)     — reliable baseline, never blocked.
  - Crawlee scraper (`hydration/html_fetch.py`) — the rich data: full
    caption, stats, duration, and the video file URL.

The scraper's fields win when both are present; oEmbed fills in whatever the
scraper couldn't get. If both come back empty, the candidate is `thin` — a
correct outcome (§5.4), not a bug. See Docs/Plans/02-tiktok-hydration.md.
"""

from __future__ import annotations

from typing import Any

from app.enums import HydrationSource
from app.platforms.base import ComplianceTier, RawObservation
from app.platforms.hydration.html_fetch import fetch_and_parse
from app.platforms.hydration.oembed import tiktok_oembed

compliance_tier = ComplianceTier.LOW


def _merge(
    url: str,
    oembed: RawObservation | None,
    scraped: RawObservation | None,
    trace: dict[str, str],
) -> RawObservation:
    if oembed is None and scraped is None:
        return RawObservation(
            platform="tiktok",
            url=url,
            payload={
                "_trace": trace,
                "hydration_source": HydrationSource.NONE.value,
                "evidence_hints": "thin",
            },
        )

    primary = scraped or oembed
    fallback = oembed if scraped else None
    assert primary is not None

    def pick(field: str) -> Any:
        value = getattr(primary, field)
        if value is None and fallback is not None:
            value = getattr(fallback, field)
        return value

    source = HydrationSource.HTML_FETCH if scraped else HydrationSource.OEMBED
    payload: dict[str, Any] = {"_trace": trace, "hydration_source": source.value}
    if scraped and scraped.payload:
        payload.update({k: v for k, v in scraped.payload.items() if k != "source"})
    if oembed and oembed.payload:
        payload["oembed_raw"] = oembed.payload.get("raw")

    return RawObservation(
        platform="tiktok",
        url=url,
        title=pick("title"),
        caption=pick("caption"),
        handle=pick("handle"),
        thumbnail_url=pick("thumbnail_url"),
        duration_seconds=pick("duration_seconds"),
        published_at=pick("published_at"),
        payload=payload,
    )


async def hydrate(url: str) -> RawObservation:
    oembed = await tiktok_oembed(url)
    scraped = await fetch_and_parse(url, "tiktok")
    trace = {
        "oembed": "ok" if oembed else "no_data",
        "scraper": (scraped.payload or {}).get("source", "no_data")
        if scraped
        else "no_data_or_blocked",
    }
    return _merge(url, oembed, scraped, trace)
