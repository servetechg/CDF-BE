"""Distill the source video into the signal set we search AND compare with.
See §4.5. Computed once, cached in Redis for 24h (`SIGNAL_CACHE_TTL_SECONDS`) —
this is what makes a media-triggered re-score nearly free.
"""

from __future__ import annotations

from dataclasses import dataclass, field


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
