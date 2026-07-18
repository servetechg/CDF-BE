"""Download every thumbnail resolution from `i.ytimg.com`. See §4.4.

`maxresdefault` 404s often — that's normal, walk down the ladder. We keep ALL
resolutions because a repost's thumbnail might be a crop or rescale of any of
them, and comparison later takes the best match across all of them.
"""

from __future__ import annotations

RESOLUTIONS = ["maxresdefault", "sddefault", "hqdefault", "mqdefault", "default"]


async def fetch_thumbnails(video_id: str) -> dict[str, bytes]:
    """Returns `{resolution: image_bytes}` for every resolution that resolved."""
    raise NotImplementedError
