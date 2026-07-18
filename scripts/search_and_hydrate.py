#!/usr/bin/env python3
"""Given a YouTube URL, find and hydrate TikTok candidates that might be a
repost of it — the full search-to-hydration pipeline, runnable from the
terminal. See Docs/Plans/03-search-and-hydrate-pipeline.md.

    uv run python scripts/search_and_hydrate.py <youtube_url> [--limit N]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from dataclasses import asdict

from app.discovery.dedupe import dedupe
from app.discovery.query_builder import build_query_battery
from app.discovery.serp.searxng import search as searxng_search
from app.discovery.source_signals import compute_source_signals_from_url
from app.platforms.tiktok import hydrate as hydrate_tiktok

_TIKTOK_VIDEO_RE = re.compile(r"tiktok\.com/@[\w.-]+/video/\d+")


async def _find_candidates(youtube_url: str, limit: int) -> list[str]:
    signals = await compute_source_signals_from_url(youtube_url)
    if signals is None:
        print("error: could not fetch YouTube video details (private/deleted/blocked)")
        return []

    battery = build_query_battery(signals)
    queries = battery.get("tiktok", [])
    if not queries:
        print("error: not enough signal to build a search query for this video")
        return []

    print(f"searching {len(queries)} quer{'y' if len(queries) == 1 else 'ies'} via SearXNG...")
    all_urls: list[str] = []
    for query in queries:
        print(f"  -> {query}")
        results = await searxng_search(query, num=10)
        all_urls.extend(r.url for r in results)

    tiktok_urls = [u for u in all_urls if _TIKTOK_VIDEO_RE.search(u)]
    return dedupe(tiktok_urls)[:limit]


async def _run(youtube_url: str, limit: int) -> list[dict]:
    candidates = await _find_candidates(youtube_url, limit)
    if not candidates:
        print("no TikTok video candidates found.")
        return []

    print(f"found {len(candidates)} candidate(s); hydrating each...")
    results = []
    for url in candidates:
        obs = await hydrate_tiktok(url)
        results.append(asdict(obs))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("youtube_url", help="the source YouTube video URL")
    parser.add_argument("--limit", type=int, default=5, help="max candidates to hydrate")
    args = parser.parse_args()

    results = asyncio.run(_run(args.youtube_url, args.limit))
    print(json.dumps(results, indent=2, default=str, ensure_ascii=False))
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main())
