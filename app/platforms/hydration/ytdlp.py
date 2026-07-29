"""Rung 3 of hydration. See §5.4 and §9.

`yt-dlp --dump-json --skip-download` — metadata only, never downloading. Behind
`ENABLE_YTDLP` (default ON, kill-switch — see Docs/Plans/04-ytdlp-download.md).
The TikTok extractor is the most breakage-prone of the three rungs, which is
why yt-dlp is kept current via the self-heal job.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.platforms.base import RawObservation

# yt-dlp's uploader/uploader_id field semantics are inconsistent ACROSS
# extractors — confirmed by direct inspection of real yt-dlp output, not
# assumed: TikTok's `uploader` is the readable @handle-slug
# ("rickastleyofficial") while `uploader_id` is an opaque numeric account id;
# YouTube's `uploader_id` is the @handle ("@RickAstleyYT") while `uploader` is
# the display name ("Rick Astley"). Picking the wrong one per-platform
# silently breaks handle-based matching without ever raising an error — found
# live, via Docs/Plans/07-db-persistence-and-scoring.md's verification: every
# genuine official TikTok repost scored as a handle mismatch, because
# "handle" was actually a numeric string.
_HANDLE_IS_UPLOADER_FIRST = {"tiktok"}


def _pick_handle(info: dict[str, Any]) -> str | None:
    extractor = (info.get("extractor_key") or "").lower()
    if extractor in _HANDLE_IS_UPLOADER_FIRST:
        handle = info.get("uploader") or info.get("uploader_id")
    else:
        handle = info.get("uploader_id") or info.get("uploader")
    return str(handle) if handle else None


async def dump_json(url: str) -> RawObservation:
    from app.platforms.ytdlp import extract_info

    info = await extract_info(url)
    published_at = None
    if info.get("timestamp"):
        published_at = datetime.fromtimestamp(int(info["timestamp"]), tz=UTC).isoformat()
    return RawObservation(
        platform=(info.get("extractor_key") or "unknown").lower(),
        url=url,
        title=info.get("title"),
        caption=info.get("description") or info.get("title"),
        handle=_pick_handle(info),
        thumbnail_url=info.get("thumbnail"),
        duration_seconds=int(info["duration"]) if info.get("duration") else None,
        published_at=published_at,
        payload={
            "source": "ytdlp",
            "uploader": info.get("uploader"),
            "uploader_url": info.get("uploader_url"),
            "channel": info.get("channel"),
            "view_count": info.get("view_count"),
            "like_count": info.get("like_count"),
            "comment_count": info.get("comment_count"),
            "repost_count": info.get("repost_count"),
            "track": info.get("track"),
            "artist": info.get("artist"),
            "album": info.get("album"),
            "tags": info.get("tags"),
            "upload_date": info.get("upload_date"),
            "width": info.get("width"),
            "height": info.get("height"),
            "fps": info.get("fps"),
            "ext": info.get("ext"),
            "availability": info.get("availability"),
            "webpage_url": info.get("webpage_url"),
        },
    )
