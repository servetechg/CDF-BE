"""`videos.list` + `channels.list`, with quota accounting. See §4.2.

Two calls, two quota units total. Google never tells you how much quota is
left, so we keep our own counter in Redis, keyed by day
(`quota:youtube:YYYYMMDD`), and alert at 80%. Metadata is cached by video ID
for 24h — re-analyzing the same video costs zero units.
"""

from __future__ import annotations


class QuotaExceeded(Exception):
    """Raised on a 403 `quotaExceeded`. Callers mark the provider run
    `rate_limited`, not `failed` — it resets tomorrow."""


async def fetch_video_metadata(video_id: str) -> dict:
    """`videos.list?part=snippet,contentDetails,statistics`. 1 unit."""
    raise NotImplementedError


async def fetch_channel_metadata(channel_id: str) -> dict:
    """`channels.list?part=snippet,statistics`. 1 unit."""
    raise NotImplementedError
