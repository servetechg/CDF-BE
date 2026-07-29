#!/usr/bin/env python3
"""Manually trigger a yt-dlp self-update (the same routine the daily arq cron
job runs). Prints the version before and after. See Docs/Plans/04-ytdlp-download.md.

    uv run python scripts/update_ytdlp.py
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
from uuid import uuid4

from app.infra.logging import bind_run, configure_logging, get_logger
from app.platforms.ytdlp import ensure_latest

log = get_logger(__name__)


def _current_version() -> str:
    try:
        out = subprocess.run(
            [sys.executable, "-m", "yt_dlp", "--version"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return out.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def main() -> int:
    configure_logging()
    bind_run(uuid4().hex[:12])

    before = _current_version()
    print(f"current yt-dlp version: {before}")

    ok = asyncio.run(ensure_latest())
    after = _current_version()

    if not ok:
        print("update failed — see logs/cdf.errors.log for details")
        return 1

    if after == before:
        print(f"already latest: {after}")
    else:
        print(f"updated: {before} -> {after}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
