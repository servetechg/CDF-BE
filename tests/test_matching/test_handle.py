"""Docs/Plans/07-db-persistence-and-scoring.md — handle similarity."""

from __future__ import annotations

from app.matching.handle import jaro_winkler, levenshtein_ratio, metaphone_match


def test_jaro_winkler_identical_is_one() -> None:
    assert jaro_winkler("rickastleyofficial", "rickastleyofficial") == 1.0


def test_jaro_winkler_close_variants_score_higher_than_unrelated() -> None:
    close = jaro_winkler("rickastley", "rickastleyofficial")
    unrelated = jaro_winkler("rickastley", "some_random_person")
    assert close > unrelated


def test_levenshtein_ratio_identical_is_one() -> None:
    assert levenshtein_ratio("marcusbuilds", "marcusbuilds") == 1.0


def test_levenshtein_ratio_one_edit_scores_high() -> None:
    assert levenshtein_ratio("marcusbuilds", "marcusbuild") > 0.9


def test_metaphone_match_sounds_alike_spellings() -> None:
    assert metaphone_match("smith", "smyth") is True


def test_metaphone_match_unrelated_words() -> None:
    assert metaphone_match("smith", "roblox") is False
