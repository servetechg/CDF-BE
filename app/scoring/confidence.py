"""The weighted combiner — "is this the same video?" See §7.1.

Missing signals are DROPPED, never zeroed: the denominator renormalizes over
only the weights actually present (§7.3). `tests/test_renormalization.py` is
the most important unit test in the service.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.matching.registry import Evidence
from app.matching.temporal import duration_score, temporal_score

SCORE_VERSION = "v2.0"


@dataclass
class Score:
    value: int
    factors: list[tuple[str, float, float]]  # (name, normalized_value, weight)
    score_version: str


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def match_confidence(ev: Evidence) -> Score:
    factors: list[tuple[str, float, float]] = []

    # heavy media signals — these dominate whenever they exist
    if ev.audio_fp_match:
        factors.append(("audio_fp", 1.0, 0.30))
    if ev.tmk_cosine is not None:
        factors.append(("tmk_pdqf", clamp01(ev.tmk_cosine), 0.25))
    if ev.videohash_hamming is not None:
        factors.append(("videohash", 1 - ev.videohash_hamming / 64, 0.15))

    # cheap URL-path signals — these carry the decision when media hasn't run
    if ev.thumb_hamming is not None:
        factors.append(("thumb_phash", 1 - min(ev.thumb_hamming, 32) / 32, 0.10))
    if ev.title_cosine is not None:
        factors.append(("title_cos", ev.title_cosine, 0.08))
    if ev.handle_jw is not None:
        factors.append(("handle_jw", ev.handle_jw, 0.05))
    if ev.dur_delta is not None:
        factors.append(("duration", duration_score(ev.dur_delta), 0.04))
    if ev.date_delta is not None:
        factors.append(("recency", temporal_score(ev.date_delta), 0.03))

    # divide by the weights that are ACTUALLY PRESENT
    total_w = sum(w for _, _, w in factors)
    if total_w == 0:
        return Score(value=0, factors=[], score_version=SCORE_VERSION)
    value = round(100 * sum(v * w for _, v, w in factors) / total_w)
    return Score(value=value, factors=factors, score_version=SCORE_VERSION)
