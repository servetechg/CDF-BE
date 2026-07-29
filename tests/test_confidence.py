"""Golden-file factor breakdowns; determinism (same evidence in -> byte-
identical score and factors out). See §7.1, §7.5, §17.
"""

from __future__ import annotations

from app.matching.registry import Evidence
from app.scoring.confidence import SCORE_VERSION, match_confidence
from app.scoring.weights import WEIGHT_PRESETS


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


# --- v3.0 (Docs/Plans/08) -------------------------------------------------


def test_score_version_is_v3() -> None:
    assert SCORE_VERSION == "v3.0"
    assert match_confidence(Evidence(title_cosine=0.5)).score_version == "v3.0"


def test_weights_come_from_the_preset_not_hardcoded_literals() -> None:
    """weights.py and confidence.py used to duplicate the numbers and could
    silently drift; confidence.py now reads the preset."""
    ev = Evidence(title_cosine=1.0, handle_jw=1.0)
    factors = {name: weight for name, _, weight in match_confidence(ev).factors}
    preset = WEIGHT_PRESETS[SCORE_VERSION]
    assert factors["title_cos"] == preset["title_cos"]
    assert factors["handle_jw"] == preset["handle_jw"]


def test_v2_preset_is_frozen_and_still_available() -> None:
    """A lead scored under v2.0 must still reproduce (§7.5)."""
    v2 = WEIGHT_PRESETS["v2.0"]
    assert v2["title_cos"] == 0.08
    assert "sound_match" not in v2
    assert "entity_overlap" not in v2


def test_sound_match_now_contributes() -> None:
    """It was fetched by quick_look() and discarded before Plan 08."""
    names = {n for n, _, _ in match_confidence(Evidence(sound_match=0.9)).factors}
    assert names == {"sound_match"}


def test_entity_overlap_now_contributes() -> None:
    names = {n for n, _, _ in match_confidence(Evidence(entity_overlap=0.8)).factors}
    assert names == {"entity_overlap"}


def test_description_and_hashtags_now_carry_real_weight() -> None:
    """Both were computed and stored under v2.0 but weighted 0 — they could
    not move the score at all."""
    score = match_confidence(Evidence(description_cosine=0.7, hashtag_jaccard=0.5))
    factors = {n: w for n, _, w in score.factors}
    assert factors["description_cos"] > 0
    assert factors["hashtag_jaccard"] > 0


def test_strong_sound_and_entity_match_scores_well() -> None:
    """The realistic 'genuine repost, no media pipeline' case: the cheap
    signals must be able to reach a confident score on their own."""
    ev = Evidence(
        sound_match=0.95, entity_overlap=0.9, title_cosine=0.7, handle_jw=0.6,
        description_cosine=0.5, hashtag_jaccard=0.4,
    )
    assert match_confidence(ev).value >= 70


def test_unknown_signal_names_cannot_crash_scoring() -> None:
    """add() looks weights up by name; a signal absent from the active preset
    is simply skipped rather than raising."""
    assert match_confidence(Evidence(vpdq_match=0.9)).value == 0
