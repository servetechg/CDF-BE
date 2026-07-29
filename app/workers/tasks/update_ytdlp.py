"""Scheduled self-heal for yt-dlp. Social extractors (TikTok/IG/FB) break
whenever those sites change their pages; this pulls the latest nightly build
daily so breakage is fixed within a day even without a failure to trigger the
update-on-failure path in `app.platforms.ytdlp`. See
Docs/Plans/04-ytdlp-download.md.
"""

from __future__ import annotations

from app.infra.logging import get_logger

log = get_logger(__name__)


async def update_ytdlp(ctx: dict) -> None:
    from app.platforms.ytdlp import ensure_latest

    ok = await ensure_latest()
    log.info("ytdlp.scheduled_update", ok=ok)
