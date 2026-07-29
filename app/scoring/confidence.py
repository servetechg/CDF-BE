"""The weighted combiner — "is this the same video?" See §7.1.

Missing signals are DROPPED, never zeroed: the denominator renormalizes over
only the weights actually present (§7.3). `tests/test_renormalization.py` is
the most important unit test in the service.

Weights come from `weights.WEIGHT_PRESETS[SCORE_VERSION]` rather than being
written out again here — Docs/Plans/08. They used to be duplicated in both
files, which meant `weights.py` and this module could silently disagree about
what a score actually meant.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.matching.registry import Evidence
from app.matching.temporal import duration_score, temporal_score
from app.scoring.weights import WEIGHT_PRESETS

SCORE_VERSION = "v3.0"
_W = WEIGHT_PRESETS[SCORE_VERSION]


@dataclass
class Score:
    value: int
    factors: list[tuple[str, float, float]]  # (name, normalized_value, weight)
    score_version: str


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def match_confidence(ev: Evidence) -> Score:
    factors: list[tuple[str, float, float]] = []

    def add(name: str, normalized: float) -> None:
        """Weights are looked up by name, so a signal that isn't in the
        active preset simply doesn't contribute (and can't crash scoring)."""
        weight = _W.get(name)
        if weight:
            factors.append((name, clamp01(normalized), weight))

    # heavy media signals — these dominate whenever they exist
    if ev.audio_fp_match:
        add("audio_fp", 1.0)
    if ev.tmk_cosine is not None:
        add("tmk_pdqf", ev.tmk_cosine)
    if ev.videohash_hamming is not None:
        add("videohash", 1 - ev.videohash_hamming / 64)

    # cheap signals — these carry the decision when media hasn't run
    if ev.sound_match is not None:
        add("sound_match", ev.sound_match)
    if ev.entity_overlap is not None:
        add("entity_overlap", ev.entity_overlap)
    if ev.thumb_hamming is not None:
        add("thumb_phash", 1 - min(ev.thumb_hamming, 32) / 32)
    if ev.title_cosine is not None:
        add("title_cos", ev.title_cosine)
    if ev.description_cosine is not None:
        add("description_cos", ev.description_cosine)
    if ev.handle_jw is not None:
        add("handle_jw", ev.handle_jw)
    if ev.hashtag_jaccard is not None:
        add("hashtag_jaccard", ev.hashtag_jaccard)
    if ev.dur_delta is not None:
        add("duration", duration_score(ev.dur_delta))
    if ev.date_delta is not None:
        add("recency", temporal_score(ev.date_delta))

    # divide by the weights that are ACTUALLY PRESENT
    total_w = sum(w for _, _, w in factors)
    if total_w == 0:
        return Score(value=0, factors=[], score_version=SCORE_VERSION)
    value = round(100 * sum(v * w for _, v, w in factors) / total_w)
    return Score(value=value, factors=factors, score_version=SCORE_VERSION)
