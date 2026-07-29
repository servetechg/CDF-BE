"""Docs/Plans/08 — TikTok sound/music-name match signal."""

from __future__ import annotations

from app.matching.sound import sound_match

_TITLE = "Rick Astley - Never Gonna Give You Up (Official Video) (4K Remaster)"


def test_exact_sound_name_scores_very_high() -> None:
    score = sound_match("Never Gonna Give You Up - Rick Astley", _TITLE, "Rick Astley")
    assert score is not None
    assert score >= 0.9


def test_original_sound_placeholder_is_not_computed() -> None:
    """TikTok's `original sound - <user>` means 'this creator's own audio' —
    it says nothing about the source, so it must be None, not 0.0."""
    assert sound_match("original sound - someuser", _TITLE, "Rick Astley") is None


def test_unrelated_sound_scores_zero() -> None:
    score = sound_match("Espresso - Sabrina Carpenter", _TITLE, "Rick Astley")
    assert score == 0.0


def test_matching_sound_beats_unrelated() -> None:
    match = sound_match("Never Gonna Give You Up", _TITLE, "Rick Astley")
    unrelated = sound_match("Some Other Track", _TITLE, "Rick Astley")
    assert match is not None and unrelated is not None
    assert match > unrelated


def test_none_when_nothing_to_compare() -> None:
    assert sound_match(None, _TITLE) is None
    assert sound_match("", _TITLE) is None
    assert sound_match("Never Gonna Give You Up", None) is None


def test_boilerplate_in_title_does_not_block_the_match() -> None:
    """'(Official Video) (4K Remaster)' is stripped by normalize_for_match,
    so it can't dilute the comparison."""
    score = sound_match("Never Gonna Give You Up", _TITLE)
    assert score is not None
    assert score >= 0.9
