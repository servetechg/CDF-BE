"""Golden-file factor breakdowns; determinism (same evidence in -> byte-
identical score and factors out). See §7.1, §7.5, §17.
"""

from __future__ import annotations

from app.matching.registry import Evidence
from app.scoring.confidence import match_confidence


def test_audio_match_dominates_the_score() -> None:
    ev = Evidence(audio_fp_match=True, title_cosine=0.2, handle_jw=0.1)
    score = match_confidence(ev)
    assert score.value > 70


def test_determinism_same_evidence_in_same_score_out() -> None:
    ev = Evidence(title_cosine=0.74, handle_jw=0.3, thumb_hamming=6)
    first = match_confidence(ev)
    second = match_confidence(ev)
    assert first.value == second.value
    assert first.factors == second.factors


def test_no_evidence_scores_zero_not_a_crash() -> None:
    score = match_confidence(Evidence())
    assert score.value == 0
