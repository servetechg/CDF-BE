"""Cheap, network-free shortlisting of TikTok candidates. See
Docs/Plans/06-tiktok-download-and-ranking.md.

Runs BEFORE the expensive rungs (yt-dlp, downloads) so those are only spent on
the candidates most likely to be a real repost. Scores on signals already on
hand from an oEmbed quick-look + the source `SourceSignals` — no video hashing,
no ML: this is a pre-filter, not the full `matching/`+`scoring/` engine.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.infra.logging import get_logger

if TYPE_CHECKING:
    from app.discovery.source_signals import SourceSignals

log = get_logger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


@dataclass
class RankedCandidate:
    url: str
    score: float
    reasons: list[str] = field(default_factory=list)


def _tokens(text: str | None) -> set[str]:
    return {w for w in _TOKEN_RE.findall((text or "").lower()) if len(w) > 2}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def score_candidate(signals: SourceSignals, url: str, look: dict[str, str]) -> RankedCandidate:
    """`look` is a `quick_look()` result: `{handle, caption, author_name, sound}`."""
    score = 0.0
    reasons: list[str] = []

    handle = (look.get("handle") or "").lower()
    guesses = [g.lower() for g in signals.handle_guesses]
    if handle and handle in guesses:
        score += 0.40
        reasons.append("handle_exact")
    elif handle and any(handle in g or g in handle for g in guesses):
        score += 0.25
        reasons.append("handle_partial")
    if "official" in handle:
        score += 0.10
        reasons.append("official_handle")

    # The sound/music name is a strong repost signal on TikTok: reposts of a
    # music video very often keep (or are tagged with) the original track name.
    sound = _tokens(look.get("sound"))
    title = _tokens(signals.title_content_words) | _tokens(signals.channel_name)
    if sound and _jaccard(sound, title) >= 0.3:
        score += 0.30
        reasons.append("sound_match")

    overlap = _jaccard(_tokens(look.get("caption")), _tokens(signals.title_content_words))
    if overlap > 0:
        score += 0.20 * overlap
        reasons.append(f"text_overlap={overlap:.2f}")

    return RankedCandidate(url=url, score=round(min(score, 1.0), 3), reasons=reasons)


def rank_candidates(
    signals: SourceSignals, pairs: list[tuple[str, dict[str, str]]]
) -> list[RankedCandidate]:
    """`pairs` = `[(url, quick_look_result), ...]`. Returns candidates sorted
    best-first; every candidate is logged with its score and reasons so the
    shortlisting decision is fully visible, not a black box."""
    ranked = [score_candidate(signals, url, look) for url, look in pairs]
    ranked.sort(key=lambda r: r.score, reverse=True)
    for r in ranked:
        log.info("candidate.scored", url=r.url, score=r.score, reasons=r.reasons)
    return ranked
