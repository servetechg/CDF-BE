"""Tiered, best-effort transcript fetch. See §4.3.

    1. youtube-transcript-api — unofficial, free, no key. Blocked from most
       cloud IP ranges (RequestBlocked / IpBlocked).
    2. yt-dlp --write-auto-subs --skip-download — same cloud-IP problem, plus
       a ToS breach. Behind ENABLE_YTDLP, default off.
    3. Give up. `transcript_source = 'none'`. NEVER a job failure — it just
       removes one signal from the scoring battery (§7.3).
"""

from __future__ import annotations

from app.enums import TranscriptSource


async def fetch_transcript(video_id: str) -> tuple[str | None, TranscriptSource]:
    """Returns `(transcript_text, source)`. `transcript_text` is `None` iff
    `source is TranscriptSource.NONE`."""
    raise NotImplementedError
