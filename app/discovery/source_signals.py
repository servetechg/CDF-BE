"""Distill the source video into the signal set we search AND compare with.
See §4.5. Computed once, cached in Redis for 24h (`SIGNAL_CACHE_TTL_SECONDS`) —
this is what makes a media-triggered re-score nearly free.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.ingest.youtube_oembed import youtube_oembed


@dataclass
class SourceSignals:
    title_clean: str = ""
    title_content_words: str = ""
    noun_chunks: list[str] = field(default_factory=list)
    channel_name: str = ""
    handle_guesses: list[str] = field(default_factory=list)
    distinctive_phrase: str = ""
    rare_hashtags: list[str] = field(default_factory=list)
    title_embedding: list[float] | None = None
    description_embedding: list[float] | None = None
    transcript_embedding: list[float] | None = None
    thumbnail_phashes: dict[str, str] = field(default_factory=dict)
    published_at: str | None = None
    duration_seconds: int | None = None


async def compute_source_signals(source_video_id: str) -> SourceSignals:
    raise NotImplementedError


async def get_cached_source_signals(source_video_id: str) -> SourceSignals | None:
    """Redis lookup only — never recomputes. Callers fall back to
    `compute_source_signals` on a cache miss."""
    raise NotImplementedError


_STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "for", "to", "and", "or",
    "is", "it", "this", "that", "with", "how", "why", "what",
}


def _clean_title(title: str) -> str:
    # strip emoji/most punctuation, collapse whitespace
    cleaned = re.sub(r"[^\w\s'-]", " ", title, flags=re.UNICODE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _content_words(title_clean: str) -> str:
    words = [w for w in title_clean.split() if w.lower() not in _STOPWORDS]
    return " ".join(words)


def _handle_guesses(channel_name: str) -> list[str]:
    base = re.sub(r"[^a-z0-9]", "", channel_name.lower())
    if not base:
        return []
    return [base, f"{base}official", f"{base}tv"]


async def compute_source_signals_from_url(youtube_url: str) -> SourceSignals | None:
    """Zero-key alternative to `compute_source_signals` — builds what we can
    from oEmbed alone (title + channel name), with no DB row required. See
    Docs/Plans/03-search-and-hydrate-pipeline.md. Returns `None` if oEmbed
    has nothing (private/deleted video, or a transient failure)."""
    data = await youtube_oembed(youtube_url)
    if data is None:
        return None
    title_clean = _clean_title(data["title"])
    channel_name = data.get("author_name") or ""
    return SourceSignals(
        title_clean=title_clean,
        title_content_words=_content_words(title_clean),
        channel_name=channel_name,
        handle_guesses=_handle_guesses(channel_name),
        thumbnail_phashes={"oembed": data.get("thumbnail_url") or ""},
    )
