"""TikTok sound/music-name match — a matching signal. See Docs/Plans/08.

The strongest *cheap* repost signal there is: a TikTok re-upload of a music
video overwhelmingly keeps the original track attached, so the sound name
("Never Gonna Give You Up - Rick Astley") echoes the source title almost
verbatim. `candidate_ranker.quick_look()` has been fetching this all along
and then throwing it away — it never became a `match_signals` row and never
moved `confidence`.

Deliberately ignores TikTok's `original sound - <user>` placeholder, which
means "this creator's own audio" and says nothing about the source.

Pure and network-free (§3 rule 2). The orchestrator additionally maxes this
against a MiniLM cosine of the same pair; this module stays embedding-free so
it's trivially unit-testable.
"""

from __future__ import annotations

import re

from app.matching.textnorm import normalize_for_match

# "original sound - someone", "sonido original - x", "son original - x":
# TikTok's own-audio placeholder, not a real track title.
_ORIGINAL_SOUND_RE = re.compile(
    r"^\s*(original\s+sound|sonido\s+original|son\s+original|som\s+original)\b",
    re.IGNORECASE,
)

_STOPWORDS = {"the", "a", "an", "and", "or", "of", "in", "on", "for", "to", "with", "feat", "ft"}


def _tokens(text: str) -> set[str]:
    return {w for w in normalize_for_match(text).split() if len(w) > 2 and w not in _STOPWORDS}


def sound_match(
    sound_name: str | None, source_title: str | None, source_channel: str | None = None
) -> float | None:
    """0-1 similarity between a TikTok sound name and the source video's
    title (+ channel), or `None` when it can't be computed — no sound name,
    a bare `original sound - x` placeholder, or nothing to compare against.

    Scoring is containment of the sound's tokens in the source's: a sound
    name is short, so requiring full Jaccard overlap against a long title
    would under-report real matches.
    """
    if not sound_name or _ORIGINAL_SOUND_RE.match(sound_name):
        return None

    sound_tokens = _tokens(sound_name)
    source_tokens = _tokens(source_title or "") | _tokens(source_channel or "")
    if not sound_tokens or not source_tokens:
        return None

    shared = sound_tokens & source_tokens
    if not shared:
        return 0.0
    return round(len(shared) / min(len(sound_tokens), len(source_tokens)), 6)
