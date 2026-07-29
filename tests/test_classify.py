"""Truth table over all six classifications, explicitly including "a
verified aggregator account must not come out as `official`". See §7.4, §17,
and Docs/Plans/07-db-persistence-and-scoring.md (classify() implementation).
"""

from __future__ import annotations

from app.enums import Classification
from app.matching.registry import Evidence
from app.scoring.classify import classify
from app.scoring.confidence import match_confidence


def test_verified_aggregator_is_never_official() -> None:
    """"Official" means the handle matches the YouTube channel's own handle —
    not a verification badge, not even a near-perfect content match. Strong
    evidence with `handle_is_official_ish=False` must cap at REPOST, never
    reach OFFICIAL, however confident the match is."""
    ev = Evidence(title_cosine=0.99, handle_jw=0.99, thumb_hamming=0)
    score = match_confidence(ev)
    result = classify(score, ev, handle_is_official_ish=False)
    assert result == Classification.REPOST
    assert result != Classification.OFFICIAL


def test_lone_thumbnail_match_caps_at_possible_repost() -> None:
    """§7.4 guardrail — even a PERFECT thumbnail match alone (hamming 0,
    which alone renormalizes to a value of 100) can't become REPOST."""
    ev = Evidence(thumb_hamming=0)
    score = match_confidence(ev)
    assert score.value == 100  # confirms this would otherwise hit the REPOST branch
    assert classify(score, ev, handle_is_official_ish=False) == Classification.POSSIBLE_REPOST


def test_thin_hydration_is_unknown_not_unrelated() -> None:
    ev = Evidence()
    score = match_confidence(ev)
    assert classify(score, ev, handle_is_official_ish=False) == Classification.UNKNOWN


def test_moderate_evidence_non_official_is_possible_repost() -> None:
    ev = Evidence(title_cosine=0.5)
    score = match_confidence(ev)
    assert classify(score, ev, handle_is_official_ish=False) == Classification.POSSIBLE_REPOST


def test_weak_evidence_non_official_is_unrelated() -> None:
    ev = Evidence(title_cosine=0.05)
    score = match_confidence(ev)
    assert classify(score, ev, handle_is_official_ish=False) == Classification.UNRELATED


def test_lone_weak_thumbnail_match_is_unrelated() -> None:
    ev = Evidence(thumb_hamming=30)  # far, low normalized score
    score = match_confidence(ev)
    assert classify(score, ev, handle_is_official_ish=False) == Classification.UNRELATED


def test_handle_official_with_corroborating_evidence_is_official() -> None:
    ev = Evidence(title_cosine=0.8, handle_jw=1.0)
    score = match_confidence(ev)
    assert classify(score, ev, handle_is_official_ish=True) == Classification.OFFICIAL


def test_handle_official_with_weak_evidence_is_possible_official() -> None:
    ev = Evidence(title_cosine=0.05)
    score = match_confidence(ev)
    assert classify(score, ev, handle_is_official_ish=True) == Classification.POSSIBLE_OFFICIAL


def test_handle_official_but_thumbnail_only_does_not_bypass_the_guardrail() -> None:
    ev = Evidence(thumb_hamming=0)
    score = match_confidence(ev)
    assert classify(score, ev, handle_is_official_ish=True) == Classification.POSSIBLE_REPOST


def test_lone_entity_match_caps_at_possible_repost() -> None:
    """Docs/Plans/08 guardrail — one shared proper noun ("Portugal") is a
    coincidence, and with no other signal present it renormalizes to 100."""
    ev = Evidence(entity_overlap=1.0)
    score = match_confidence(ev)
    assert score.value == 100  # would otherwise hit the REPOST branch
    assert classify(score, ev, handle_is_official_ish=False) == Classification.POSSIBLE_REPOST


def test_entity_match_with_corroboration_can_reach_repost() -> None:
    """The guardrail must only fire when entity_overlap is ALONE."""
    ev = Evidence(entity_overlap=0.95, sound_match=0.95, title_cosine=0.9)
    score = match_confidence(ev)
    assert classify(score, ev, handle_is_official_ish=False) == Classification.REPOST
