"""TikTok adapter. Discovery relies entirely on Google dorking (§5.1) since
Display API only returns the authenticated user's own videos and Research API
bans commercial use. Hydration merges three sources into one `RawObservation`,
tried in order of capability for the task (see
Docs/Plans/06-tiktok-download-and-ranking.md):

  - yt-dlp (`hydration/ytdlp.py`)      — primary. Resolves TikTok's signed CDN
    correctly and returns the richest stats (views/likes/comments/duration).
  - Crawlee scraper (`hydration/html_fetch.py`) — secondary enrichment: full
    caption, stats, and the video file URL, when it isn't blocked.
  - oEmbed (`hydration/oembed.py`)     — baseline fill, never blocked.

Earlier sources' fields win; later ones fill in whatever's still missing. If
all three come back empty, the candidate is `thin` — a correct outcome (§5.4),
not a bug. See Docs/Plans/02-tiktok-hydration.md.
"""

from __future__ import annotations

import re
from typing import Any

from app.enums import HydrationSource
from app.infra.logging import get_logger
from app.platforms.base import ComplianceTier, RawObservation
from app.platforms.hydration.html_fetch import fetch_and_parse
from app.platforms.hydration.oembed import tiktok_oembed
from app.platforms.hydration.ytdlp import dump_json as ytdlp_dump
from app.platforms.ytdlp import YtdlpDisabled, YtdlpError

compliance_tier = ComplianceTier.LOW

log = get_logger(__name__)

# TikTok's oEmbed `html` embeds the sound name as `♬ <name>` (in both the
# anchor's `title` attribute and its text) — a strong repost signal we can
# read for free, no extra request.
_SOUND_RE = re.compile(r"♬\s*([^\"<]+)")


def _merge(
    url: str,
    ytdlp_obs: RawObservation | None,
    scraped: RawObservation | None,
    oembed: RawObservation | None,
    trace: dict[str, str],
) -> RawObservation:
    sources = [s for s in (ytdlp_obs, scraped, oembed) if s is not None]
    if not sources:
        return RawObservation(
            platform="tiktok",
            url=url,
            payload={
                "_trace": trace,
                "hydration_source": HydrationSource.NONE.value,
                "evidence_hints": "thin",
            },
        )

    primary, fallbacks = sources[0], sources[1:]

    def pick(field: str) -> Any:
        value = getattr(primary, field)
        for fb in fallbacks:
            if value is not None:
                break
            value = getattr(fb, field)
        return value

    if ytdlp_obs is not None:
        source = HydrationSource.YTDLP
    elif scraped is not None:
        source = HydrationSource.HTML_FETCH
    else:
        source = HydrationSource.OEMBED

    # Flattened lowest-priority-first so a higher-priority source's fields
    # (set later) win on key collisions, while distinct keys from each source
    # (e.g. scraper's `video_url`/`stats` vs. yt-dlp's `view_count`/`like_count`)
    # all survive into one richer payload.
    payload: dict[str, Any] = {"_trace": trace, "hydration_source": source.value}
    if oembed and oembed.payload:
        payload["oembed_raw"] = oembed.payload.get("raw")
    if scraped and scraped.payload:
        payload.update({k: v for k, v in scraped.payload.items() if k != "source"})
    if ytdlp_obs and ytdlp_obs.payload:
        payload.update({k: v for k, v in ytdlp_obs.payload.items() if k != "source"})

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


def _is_complete(obs: RawObservation | None) -> bool:
    """True when yt-dlp alone already answered everything the lower rungs
    would have added, so they can be skipped entirely (Docs/Plans/09).

    Before Plan 09 widened yt-dlp's payload, the scraper was the ONLY source
    of comment/share counts, so it was always worth running. Now yt-dlp
    carries them, and the scraper's marginal value on a complete observation
    is close to zero — while its cost is enormous at scale: a blocked HTTP
    scrape falls through to a headless BROWSER per candidate. Found live on a
    305-candidate run, where that fallback dominated the entire hydrate stage.
    """
    if obs is None:
        return False
    payload = obs.payload or {}
    return bool(
        obs.title
        and obs.handle
        and obs.duration_seconds is not None
        and payload.get("view_count") is not None
    )


async def hydrate(url: str) -> RawObservation:
    log.info("hydrate.start", url=url, platform="tiktok")

    ytdlp_obs: RawObservation | None = None
    try:
        ytdlp_obs = await ytdlp_dump(url)  # most capable rung for TikTok — tried first
        log.info("hydrate.ytdlp.ok", url=url)
    except YtdlpDisabled:
        log.info("hydrate.ytdlp.skipped", url=url, reason="ENABLE_YTDLP=false")
    except YtdlpError as exc:
        log.warning("hydrate.ytdlp.miss", url=url, error=str(exc))

    # oEmbed is cheap (one keyless GET) and is the only source of the `♬ sound`
    # name, so it always runs. The SCRAPER is the expensive one and only earns
    # its cost when yt-dlp left real gaps.
    oembed = await tiktok_oembed(url)
    if _is_complete(ytdlp_obs):
        scraped = None
        log.info("hydrate.scraper.skipped", url=url, reason="ytdlp observation complete")
    else:
        scraped = await fetch_and_parse(url, "tiktok")

    trace = {
        "ytdlp": "ok" if ytdlp_obs else "miss",
        "oembed": "ok" if oembed else "no_data",
        "scraper": (scraped.payload or {}).get("source", "no_data")
        if scraped
        else "no_data_or_blocked",
    }
    result = _merge(url, ytdlp_obs, scraped, oembed, trace)

    # The sound/music name is the strongest cheap repost signal (Docs/Plans/08).
    # oEmbed's embed HTML carries it directly; when oEmbed misses (or has no
    # sound), yt-dlp's `track` field (Docs/Plans/09 widened the payload to
    # include it) is the same information from a different rung. Persisting it
    # on the payload means it lands in `candidate_videos.hydrated_metadata`
    # too, so the network-free re-score path can use it as well.
    sound = _sound_from_oembed(oembed) or (result.payload or {}).get("track")
    if sound and result.payload is not None:
        result.payload["sound"] = sound

    log.info(
        "hydrate.result",
        url=url,
        hydration_source=(result.payload or {}).get("hydration_source"),
        video_url_present=bool((result.payload or {}).get("video_url")),
        sound=sound or "",
        thin=(result.payload or {}).get("evidence_hints") == "thin",
    )
    return result


def _sound_from_oembed(oembed: RawObservation | None) -> str | None:
    """Pull the `♬ <track name>` out of TikTok's oEmbed embed HTML."""
    if oembed is None:
        return None
    html = ((oembed.payload or {}).get("raw") or {}).get("html") or ""
    match = _SOUND_RE.search(html)
    return match.group(1).strip() if match else None


async def quick_look(url: str) -> dict[str, str]:
    """Cheap, oEmbed-only preview used to rank/shortlist candidates BEFORE
    spending yt-dlp on them (see `discovery/candidate_ranker.py`). Never
    raises — a miss just yields an empty dict, which scores as 0."""
    obs = await tiktok_oembed(url)
    if obs is None:
        return {}
    raw = (obs.payload or {}).get("raw") or {}
    return {
        "handle": obs.handle or "",
        "caption": obs.caption or "",
        "author_name": raw.get("author_name") or "",
        "sound": _sound_from_oembed(obs) or "",
    }
