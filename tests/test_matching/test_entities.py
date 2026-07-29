"""Docs/Plans/08 — entity/keyword overlap signal."""

from __future__ import annotations

from app.matching.entities import entity_overlap

_SOURCE = "Cristiano Ronaldo Goal | Portugal 2-1 Croatia | FIFA World Cup 2026"


def test_matching_caption_scores_high() -> None:
    score = entity_overlap(_SOURCE, "RONALDO scores vs Croatia 🔥 #Ronaldo #WorldCup")
    assert score is not None
    assert score > 0.5


def test_unrelated_caption_scores_zero() -> None:
    score = entity_overlap(_SOURCE, "Baking sourdough bread at home with Sarah")
    assert score == 0.0


def test_matching_beats_unrelated() -> None:
    match = entity_overlap(_SOURCE, "Ronaldo goal Portugal Croatia")
    unrelated = entity_overlap(_SOURCE, "Minecraft speedrun world record")
    assert match is not None and unrelated is not None
    assert match > unrelated


def test_none_when_either_side_has_no_entities() -> None:
    """'Not computed' — never a fake zero (§7.3)."""
    assert entity_overlap(_SOURCE, "") is None
    assert entity_overlap("", "Ronaldo") is None
    assert entity_overlap(None, None) is None
    # lowercase filler has no proper nouns / numbers to extract
    assert entity_overlap(_SOURCE, "the and of in on") is None


def test_single_shared_entity_is_damped() -> None:
    """One shared proper noun is a coincidence, not evidence — it must not
    score full containment."""
    single = entity_overlap(_SOURCE, "Portugal")
    assert single is not None
    assert single <= 0.5


def test_two_shared_entities_beat_one() -> None:
    one = entity_overlap(_SOURCE, "Portugal")
    two = entity_overlap(_SOURCE, "Portugal Croatia")
    assert one is not None and two is not None
    assert two > one


def test_score_never_exceeds_one() -> None:
    assert (entity_overlap("Ronaldo Portugal", "Ronaldo Portugal") or 0) <= 1.0
