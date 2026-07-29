#!/usr/bin/env python3
"""Download a real social-media video into object storage via yt-dlp — proves
the CDN "Access Denied" hotlink-protection blocker from Plan 03's testing is
fixed. See Docs/Plans/04-ytdlp-download.md.

    uv run python scripts/download_video.py <url>
    uv run python scripts/download_video.py <url> --info-only
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from uuid import uuid4

from app.infra.logging import bind_run, configure_logging
from app.platforms.ytdlp import YtdlpError, download_to_storage, extract_info


def main() -> int:
    configure_logging()
    bind_run(uuid4().hex[:12])

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="social-media video URL (TikTok/Instagram/Facebook/YouTube)")
    parser.add_argument(
        "--info-only", action="store_true", help="print metadata only, don't download"
    )
    args = parser.parse_args()

    try:
        if args.info_only:
            info = asyncio.run(extract_info(args.url))
            keep = {
                k: info.get(k)
                for k in (
                    "id",
                    "title",
                    "uploader_id",
                    "duration",
                    "view_count",
                    "like_count",
                    "ext",
                    "webpage_url",
                )
            }
            print(json.dumps(keep, indent=2, ensure_ascii=False))
        else:
            result = asyncio.run(download_to_storage(args.url))
            print(json.dumps(asdict(result), indent=2))
    except YtdlpError as exc:
        print(f"error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
