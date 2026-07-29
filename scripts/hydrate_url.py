#!/usr/bin/env python3
"""Hydrate a real social-media URL from the terminal and print what we learned.

    uv run python scripts/hydrate_url.py <url>
    uv run python scripts/hydrate_url.py <url> --download   # best-effort video pull

See Docs/Plans/02-tiktok-hydration.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from uuid import uuid4

from app.infra.logging import bind_run, configure_logging, get_logger
from app.platforms.detect import UnknownPlatform, hydrate

log = get_logger(__name__)


def main() -> int:
    configure_logging()
    bind_run(uuid4().hex[:12])

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="social-media video URL (TikTok supported)")
    parser.add_argument(
        "--download",
        action="store_true",
        help="if a video URL was scraped, stream it to object storage (needs MinIO)",
    )
    args = parser.parse_args()

    try:
        obs = asyncio.run(hydrate(args.url))
    except (UnknownPlatform, NotImplementedError) as exc:
        log.error("hydrate_url.fail", url=args.url, error=str(exc))
        print(f"error: {exc}")
        return 2

    print(json.dumps(asdict(obs), indent=2, default=str, ensure_ascii=False))

    if args.download:
        video_url = (obs.payload or {}).get("video_url")
        if not video_url:
            log.warning("hydrate_url.download.skipped", reason="no video_url from hydration")
            print("\n--download: no video URL was scraped (oEmbed alone can't provide it).")
            return 0
        from app.scraping import download_to_storage

        key = f"tiktok/{obs.url.rstrip('/').split('/')[-1]}.mp4"
        n = asyncio.run(download_to_storage(video_url, key))
        print(f"\ndownloaded {n} bytes -> tmp/{key}")

    return 0 if obs.payload and obs.payload.get("evidence_hints") != "thin" else 1


if __name__ == "__main__":
    sys.exit(main())
