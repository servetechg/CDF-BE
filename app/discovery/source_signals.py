"""Distill the source video into the signal set we search AND compare with.
See §4.5. Computed once, cached in Redis for 24h (`SIGNAL_CACHE_TTL_SECONDS`) —
this is what makes a media-triggered re-score nearly free.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.infra.logging import get_logger
from app.ingest.youtube_oembed import youtube_oembed

log = get_logger(__name__)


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


def handle_guesses(channel_name: str) -> list[str]:
    base = re.sub(r"[^a-z0-9]", "", channel_name.lower())
    if not base:
        return []
    return [base, f"{base}official", f"{base}tv"]


# --------------------------------------------------------------------------
# Full-metadata signal extraction (Docs/Plans/08)
#
# `compute_source_signals_from_url` below only ever had oEmbed's title +
# channel to work with, so `distinctive_phrase`, `noun_chunks`, and
# `rare_hashtags` were declared on SourceSignals but NEVER populated — two of
# the six query slots always skipped, and the query battery degenerated to
# "whole title as an exact phrase" + "bare channel handle". These helpers fix
# that by using the yt-dlp `info` dict the orchestrator already holds.
# --------------------------------------------------------------------------

# Platform boilerplate that carries no matching signal and pollutes both
# search queries and text similarity.
_BOILERPLATE_RE = re.compile(
    r"\b(official\s+(music\s+)?video|official\s+audio|official\s+trailer"
    r"|lyric(s)?(\s+video)?|4k|hd|uhd|remaster(ed)?|full\s+video|music\s+video"
    r"|mv|audio|visualizer)\b",
    re.IGNORECASE,
)

# URLs, and the boilerplate CTA sentences that dominate most descriptions.
_URL_RE = re.compile(r"https?://\S+|www\.\S+")
_CTA_RE = re.compile(
    r"^\s*(subscribe|follow|listen|stream|download|buy|shop|watch|check out|"
    r"click|visit|get your|order|available now|out now|tickets)\b",
    re.IGNORECASE,
)

# A capitalised run of 1+ words ("Cristiano Ronaldo", "FIFA World Cup"), or a
# scoreline/number/year token ("2-1", "2026"). Cheap proper-noun extraction,
# no NLP model — see also matching/textnorm.py for the matching-side twin.
_PROPER_RE = re.compile(r"\b(?:[A-Z][\w''-]*(?:\s+[A-Z][\w''-]*)*)\b")
# Matches both the ASCII hyphen and the unicode en-dash deliberately: real
# scorelines and titles are written with either.
_NUMERIC_RE = re.compile("\\b\\d+(?:[-\\u2013]\\d+)?\\b")

_HASHTAG_RE = re.compile(r"#(\w+)")

# Ubiquitous tags that say nothing about WHICH video this is. `rare_hashtags`
# is meant to be IDF-ranked (§5.2); with no corpus to compute IDF against, a
# stoplist of the known-worthless ones is the honest approximation — and the
# guarantee the design doc actually cares about ("never #fyp") is preserved.
_JUNK_TAGS = {
    "fyp", "foryou", "foryoupage", "viral", "trending", "tiktok", "shorts",
    "reels", "explore", "video", "youtube", "subscribe", "like", "follow",
    "music", "new", "hd", "4k", "official",
}


def _description_body(description: str | None) -> str:
    """Description minus URLs and CTA lines — what's left is the part that
    actually describes the video."""
    if not description:
        return ""
    lines = []
    for raw_line in description.splitlines():
        line = _URL_RE.sub(" ", raw_line).strip()
        if not line or _CTA_RE.match(line):
            continue
        lines.append(line)
    return " ".join(lines)


def _distinctive_phrase(description: str | None) -> str:
    """The longest quoted phrase in the description, else the longest
    capitalised multi-word run — the bit most likely to be echoed verbatim by
    a re-uploader. Returns "" when the description has nothing usable, which
    `query_builder._is_empty_term` already skips cleanly."""
    body = _description_body(description)
    if not body:
        return ""
    quoted = re.findall(r"[\"“”'']([^\"“”'']{8,120})[\"“”'']", body)
    if quoted:
        return max(quoted, key=len).strip()
    multiword = [m.strip() for m in _PROPER_RE.findall(body) if len(m.split()) >= 2]
    return max(multiword, key=len).strip() if multiword else ""


def _noun_chunks(title: str, description: str | None, limit: int = 4) -> list[str]:
    """Capitalised runs + numeric/scoreline tokens from the title (and, as a
    top-up, the description body). Deduped, longest-first — the most
    identifying phrases lead."""
    chunks: list[str] = []
    seen: set[str] = set()
    for text in (title, _description_body(description)):
        if not text:
            continue
        for match in _PROPER_RE.findall(text):
            phrase = match.strip()
            key = phrase.lower()
            if len(phrase) < 3 or key in seen or _BOILERPLATE_RE.fullmatch(phrase):
                continue
            seen.add(key)
            chunks.append(phrase)
    for num in _NUMERIC_RE.findall(title or ""):
        if num not in seen and len(num) >= 2:
            seen.add(num)
            chunks.append(num)
    chunks.sort(key=lambda c: len(c.split()), reverse=True)
    return chunks[:limit]


def _rare_hashtags(tags: list[str], description: str | None, limit: int = 4) -> list[str]:
    """yt-dlp `tags` + inline `#hashtags` from the description, minus the
    junk stoplist. Longest-first as a crude rarity proxy."""
    found = {t.strip().lstrip("#").lower() for t in tags if t and t.strip()}
    found |= {h.lower() for h in _HASHTAG_RE.findall(description or "")}
    kept = [t for t in found if t not in _JUNK_TAGS and len(t) > 3]
    kept.sort(key=len, reverse=True)
    return kept[:limit]


def _published_at(info: dict[str, Any]) -> str | None:
    if info.get("timestamp"):
        return datetime.fromtimestamp(int(info["timestamp"]), tz=UTC).isoformat()
    upload_date = info.get("upload_date")  # yt-dlp's YYYYMMDD fallback
    if upload_date and len(str(upload_date)) == 8:
        try:
            return datetime.strptime(str(upload_date), "%Y%m%d").replace(tzinfo=UTC).isoformat()
        except ValueError:
            return None
    return None


def build_source_signals(info: dict[str, Any]) -> SourceSignals:
    """Build from the FULL yt-dlp info dict (title, description, tags,
    duration, upload date) rather than oEmbed's title+channel. This is what
    finally populates `distinctive_phrase` / `noun_chunks` / `rare_hashtags`
    — the fields `compute_source_signals_from_url` leaves permanently empty.
    See Docs/Plans/08."""
    title = info.get("title") or ""
    title_clean = _clean_title(title)
    channel = info.get("uploader") or info.get("channel") or ""
    tags = [str(t) for t in (info.get("tags") or [])]

    signals = SourceSignals(
        title_clean=title_clean,
        title_content_words=_content_words(title_clean),
        noun_chunks=_noun_chunks(title, info.get("description")),
        channel_name=channel,
        handle_guesses=handle_guesses(channel),
        distinctive_phrase=_distinctive_phrase(info.get("description")),
        rare_hashtags=_rare_hashtags(tags, info.get("description")),
        thumbnail_phashes={"source": info.get("thumbnail") or ""},
        published_at=_published_at(info),
        duration_seconds=info.get("duration"),
    )
    log.info(
        "signals.built",
        source="ytdlp_info",
        title_clean=title_clean,
        channel_name=channel,
        handle_guesses_count=len(signals.handle_guesses),
        noun_chunks=signals.noun_chunks,
        distinctive_phrase=signals.distinctive_phrase[:80],
        rare_hashtags=signals.rare_hashtags,
    )
    return signals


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
    guesses = handle_guesses(channel_name)
    log.info(
        "signals.built",
        url=youtube_url,
        title_clean=title_clean,
        channel_name=channel_name,
        handle_guesses_count=len(guesses),
    )
    return SourceSignals(
        title_clean=title_clean,
        title_content_words=_content_words(title_clean),
        channel_name=channel_name,
        handle_guesses=guesses,
        thumbnail_phashes={"oembed": data.get("thumbnail_url") or ""},
    )
