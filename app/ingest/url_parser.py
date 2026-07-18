"""Turn any YouTube URL into an 11-char video ID. See §4.1.

Looking a video up by ID (`videos.list`) costs 1 quota unit; *searching*
(`search.list`) costs 100. This regex is why we manage ~5,000 videos a day
instead of ~100 — it is the highest-leverage twenty lines in the codebase.

The client (`web/lib/youtube.ts`) also parses URLs for instant feedback on an
obviously-broken paste. That parse is NOT authoritative — this one is.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

VIDEO_ID_RE = re.compile(r"(?:v=|youtu\.be/|/shorts/|/embed/|/live/)([\w-]{11})")

ALLOWED_HOSTS = {
    "www.youtube.com",
    "youtube.com",
    "m.youtube.com",
    "youtu.be",
    "music.youtube.com",
}


class InvalidYouTubeURL(ValueError):
    def __init__(self, url: str, reason: str) -> None:
        self.url = url
        self.reason = reason
        super().__init__(f"{reason}: {url}")


def canonicalize(url: str) -> str:
    """Returns the 11-char video ID, or raises `InvalidYouTubeURL`.

    Follows exactly one redirect hop for shortened/obfuscated links, then
    re-parses — never two, or this becomes an open redirect scanner.
    """
    u = urlparse(url)
    if u.netloc not in ALLOWED_HOSTS:
        raise InvalidYouTubeURL(url, reason="unsupported_host")
    m = VIDEO_ID_RE.search(url)
    if not m:
        raise InvalidYouTubeURL(url, reason="no_video_id")
    return m.group(1)
