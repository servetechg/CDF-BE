"""THE MOST IMPORTANT UNIT TEST IN THE SERVICE. See §7.3.

A candidate with only text evidence must be scored fairly ON text evidence,
not punished for the media evidence nobody gathered. Missing signals are
dropped from both the numerator and the denominator — never zeroed.
"""

from __future__ import annotations

from app.matching.registry import Evidence
from app.scoring.confidence import match_confidence


def test_missing_media_signals_do_not_punish_the_score() -> None:
    """A URL-path-only candidate (title + handle, no media pipeline run)
    should score on par with what a strong text/handle match deserves — not
    be dragged down by the absent audio_fp/tmk/videohash weights."""
    text_only = Evidence(title_cosine=0.9, handle_jw=0.9)
    score = match_confidence(text_only)
    # only title_cos (0.08) + handle_jw (0.05) are present; renormalized,
    # a near-perfect match on both should score near 100, not near 10.
    assert score.value > 85


def test_present_factor_names_match_available_evidence() -> None:
    ev = Evidence(title_cosine=0.5)
    score = match_confidence(ev)
    names = {name for name, _, _ in score.factors}
    assert names == {"title_cos"}
