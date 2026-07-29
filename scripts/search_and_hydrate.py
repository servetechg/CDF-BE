#!/usr/bin/env python3
"""Given a YouTube URL, pull its complete details, download the source video
itself, then find, rank, hydrate, and download the TikTok candidates most
likely to be a repost of it — the full search-to-hydration pipeline, runnable
from the terminal. See Docs/Plans/03-search-and-hydrate-pipeline.md,
Docs/Plans/04-ytdlp-download.md, and
Docs/Plans/06-tiktok-download-and-ranking.md.

    uv run python scripts/search_and_hydrate.py <youtube_url> [--limit N]
    uv run python scripts/search_and_hydrate.py <youtube_url> --no-source-download
    uv run python scripts/search_and_hydrate.py <youtube_url> --no-candidate-download
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from dataclasses import asdict
from uuid import uuid4

from app.config import settings
from app.discovery.candidate_ranker import RankedCandidate, rank_candidates
from app.discovery.dedupe import dedupe
from app.discovery.query_builder import build_query_battery
from app.discovery.serp.searxng import search as searxng_search
from app.discovery.source_signals import SourceSignals, compute_source_signals_from_url
from app.infra.logging import bind_run, configure_logging, get_logger
from app.platforms.tiktok import hydrate as hydrate_tiktok
from app.platforms.tiktok import quick_look
from app.platforms.ytdlp import YtdlpDisabled, YtdlpError, download_to_storage, extract_info

log = get_logger(__name__)

_TIKTOK_VIDEO_RE = re.compile(r"tiktok\.com/@[\w.-]+/video/\d+")

# Progressive (pre-muxed) formats need no ffmpeg merge step — the default
# `bv*+ba/b` does, and ffmpeg only lives on the media-worker image (see
# Dockerfile), not here. Trades peak resolution for a download that always
# works on this image; fine for the matching/hashing use case. TikTok itself
# is single-file, so this is lossless there.
_SOURCE_DOWNLOAD_FORMAT = "best[ext=mp4]/best"
_CANDIDATE_DOWNLOAD_FORMAT = "best[ext=mp4]/best"

_INFO_FIELDS = (
    "id",
    "title",
    "description",
    "uploader",
    "uploader_id",
    "channel_id",
    "duration",
    "view_count",
    "like_count",
    "comment_count",
    "upload_date",
    "tags",
    "categories",
    "thumbnail",
    "webpage_url",
)


async def _fetch_source_video(youtube_url: str, download: bool) -> dict:
    """Complete YouTube details (via yt-dlp, richer than oEmbed) + the real
    video file downloaded into storage. Never raises — a failure here just
    means `source_video` is null in the output, it doesn't kill the run."""
    log.info("source_video.fetch.start", url=youtube_url)
    try:
        info = await extract_info(youtube_url)
    except YtdlpDisabled:
        log.warning("source_video.fetch.skipped", url=youtube_url, reason="ENABLE_YTDLP=false")
        return {"info": None, "download": None}
    except YtdlpError as exc:
        log.error("source_video.fetch.fail", url=youtube_url, error=str(exc))
        return {"info": None, "download": None}

    result: dict = {"info": {k: info.get(k) for k in _INFO_FIELDS}, "download": None}

    if download:
        try:
            dl = await download_to_storage(
                youtube_url, prefix="tmp/youtube_source", fmt=_SOURCE_DOWNLOAD_FORMAT
            )
        except YtdlpError as exc:
            log.error("source_video.download.fail", url=youtube_url, error=str(exc))
        else:
            result["download"] = asdict(dl)

    log.info("source_video.fetch.ok", url=youtube_url, downloaded=result["download"] is not None)
    return result


async def _search_tiktok(signals: SourceSignals) -> list[str]:
    """All raw SERP hit URLs across the TikTok query battery. Each query and
    each hit is logged individually (see `query_builder.py`/`serp/searxng.py`)
    so the whole search decision is traceable, not just a final count."""
    battery = build_query_battery(signals)
    queries = battery.get("tiktok", [])
    if not queries:
        log.error("search_and_hydrate.fail", error="empty query battery")
        print("error: not enough signal to build a search query for this video")
        return []

    urls: list[str] = []
    for q in queries:
        results = await searxng_search(q.text, num=10)
        urls.extend(r.url for r in results)
    return urls


async def _shortlist_candidates(
    signals: SourceSignals, urls: list[str], limit: int
) -> list[RankedCandidate]:
    """Phase 1 — cheap: an oEmbed-only quick-look + ranking per candidate, no
    yt-dlp/downloads yet. Only the top `limit` go on to Phase 2."""
    looks = await asyncio.gather(*(quick_look(u) for u in urls))
    ranked = rank_candidates(signals, list(zip(urls, looks, strict=True)))
    shortlist = ranked[:limit]
    log.info(
        "candidates.selected",
        selected=[r.url for r in shortlist],
        scores=[r.score for r in shortlist],
    )
    return shortlist


async def _hydrate_and_download(
    shortlist: list[RankedCandidate], download_candidates: bool
) -> list[dict]:
    """Phase 2 — expensive: the full yt-dlp-primary hydration ladder, plus an
    optional real download, spent only on the shortlisted winners.
    `candidate_download_max` caps downloads even if `--limit` is larger."""
    out = []
    for i, r in enumerate(shortlist):
        obs = await hydrate_tiktok(r.url)
        download = None
        if download_candidates and i < settings.candidate_download_max:
            try:
                dl = await download_to_storage(
                    r.url, prefix="tmp/tiktok_candidate", fmt=_CANDIDATE_DOWNLOAD_FORMAT
                )
            except YtdlpError as exc:
                log.error("candidate.download.fail", url=r.url, error=str(exc))
            else:
                download = asdict(dl)
        out.append(
            {
                **asdict(obs),
                "rank_score": r.score,
                "rank_reasons": r.reasons,
                "download": download,
            }
        )
    return out


async def _run(
    youtube_url: str, limit: int, download_source: bool, download_candidates: bool
) -> dict:
    source_video = await _fetch_source_video(youtube_url, download_source)

    signals = await compute_source_signals_from_url(youtube_url)
    if signals is None:
        log.error("search_and_hydrate.fail", url=youtube_url, error="no youtube details")
        print("error: could not fetch YouTube video details (private/deleted/blocked)")
        return {"source_video": source_video, "candidates": []}

    raw_urls = await _search_tiktok(signals)
    tiktok_urls = [u for u in raw_urls if _TIKTOK_VIDEO_RE.search(u)]
    deduped = dedupe(tiktok_urls)
    log.info("candidates.funnel", raw=len(raw_urls), tiktok=len(tiktok_urls), deduped=len(deduped))
    if not deduped:
        log.warning("search_and_hydrate.empty", url=youtube_url)
        print("no TikTok video candidates found.")
        return {"source_video": source_video, "candidates": []}

    shortlist = await _shortlist_candidates(signals, deduped, limit)
    candidates = await _hydrate_and_download(shortlist, download_candidates)
    return {"source_video": source_video, "candidates": candidates}


def main() -> int:
    configure_logging()
    bind_run(uuid4().hex[:12])

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("youtube_url", help="the source YouTube video URL")
    parser.add_argument("--limit", type=int, default=5, help="max candidates to shortlist")
    parser.add_argument(
        "--no-source-download",
        action="store_true",
        help="skip downloading the source YouTube video file (still extracts full details)",
    )
    parser.add_argument(
        "--no-candidate-download",
        action="store_true",
        help="skip downloading shortlisted TikTok candidates (still hydrates full details)",
    )
    args = parser.parse_args()

    download_candidates = not args.no_candidate_download and settings.enable_candidate_download
    result = asyncio.run(
        _run(args.youtube_url, args.limit, not args.no_source_download, download_candidates)
    )
    print(json.dumps(result, indent=2, default=str, ensure_ascii=False))
    return 0 if result["candidates"] else 1


if __name__ == "__main__":
    sys.exit(main())
