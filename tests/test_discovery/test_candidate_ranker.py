"""Docs/Plans/06-tiktok-download-and-ranking.md — the cheap, network-free
candidate shortlisting ranker."""

from __future__ import annotations

from app.discovery.candidate_ranker import rank_candidates, score_candidate
from app.discovery.source_signals import SourceSignals


def _signals(**overrides: object) -> SourceSignals:
    base = {
        "title_content_words": "never gonna give you up",
        "channel_name": "Rick Astley",
        "handle_guesses": ["rickastley", "rickastleyofficial", "rickastleytv"],
    }
    base.update(overrides)
    return SourceSignals(**base)  # type: ignore[arg-type]


def test_handle_exact_scores_higher_than_handle_partial() -> None:
    sig = _signals()
    exact = score_candidate(sig, "u1", {"handle": "rickastleyofficial"})
    partial = score_candidate(sig, "u2", {"handle": "rickastley_fan"})
    assert exact.score > partial.score
    assert "handle_exact" in exact.reasons
    assert "handle_partial" in partial.reasons


def test_no_signals_scores_zero() -> None:
    sig = _signals()
    result = score_candidate(sig, "u1", {})
    assert result.score == 0.0
    assert result.reasons == []


def test_sound_match_fires_on_matching_track_name() -> None:
    sig = _signals()
    look = {"handle": "someuser", "sound": "Never Gonna Give You Up - Rick Astley"}
    result = score_candidate(sig, "u1", look)
    assert "sound_match" in result.reasons
    assert result.score > 0.0


def test_sound_match_does_not_fire_on_unrelated_track() -> None:
    sig = _signals()
    look = {"handle": "someuser", "sound": "original sound - completely unrelated"}
    result = score_candidate(sig, "u1", look)
    assert "sound_match" not in result.reasons


def test_text_overlap_contributes_partial_score() -> None:
    sig = _signals()
    look = {"caption": "never gonna give you up again tonight"}
    result = score_candidate(sig, "u1", look)
    assert any(r.startswith("text_overlap=") for r in result.reasons)
    assert result.score > 0.0


def test_rank_candidates_sorts_best_first() -> None:
    sig = _signals()
    pairs = [
        ("unrelated", {"handle": "some_random_person", "caption": "roblox pressure gameplay"}),
        ("official", {"handle": "rickastleyofficial", "sound": "Never Gonna Give You Up"}),
        ("partial", {"handle": "rickastley_fanpage"}),
    ]
    ranked = rank_candidates(sig, pairs)
    assert ranked[0].url == "official"
    assert ranked[0].score >= ranked[1].score >= ranked[2].score


def test_score_is_capped_at_one() -> None:
    sig = _signals()
    look = {
        "handle": "rickastleyofficial",
        "sound": "Never Gonna Give You Up - Rick Astley",
        "caption": "never gonna give you up",
    }
    result = score_candidate(sig, "u1", look)
    assert result.score <= 1.0
