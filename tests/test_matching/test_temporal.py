"""Docs/Plans/07-db-persistence-and-scoring.md — duration/recency curves."""

from __future__ import annotations

from app.matching.temporal import duration_score, temporal_score


def test_duration_score_full_within_reencode_tolerance() -> None:
    assert duration_score(0.0) == 1.0
    assert duration_score(2.0) == 1.0
    assert duration_score(-2.0) == 1.0


def test_duration_score_zero_once_clearly_a_clip() -> None:
    assert duration_score(60.0) == 0.0
    assert duration_score(120.0) == 0.0


def test_duration_score_decays_between_tolerance_and_clip() -> None:
    mid = duration_score(30.0)
    assert 0.0 < mid < 1.0
    assert duration_score(10.0) > duration_score(40.0)


def test_temporal_score_full_at_and_soon_after_source() -> None:
    assert temporal_score(0.0) == 1.0
    assert temporal_score(30.0) == 1.0


def test_temporal_score_zero_when_posted_well_before_source() -> None:
    assert temporal_score(-30.0) == 0.0


def test_temporal_score_small_negative_delta_tolerated() -> None:
    """Cross-posting/timezone slop — a few days early shouldn't be punished."""
    assert temporal_score(-1.0) == 1.0


def test_temporal_score_decays_slowly_beyond_thirty_days() -> None:
    assert temporal_score(100.0) < 1.0
    assert temporal_score(100.0) > temporal_score(300.0)
    assert temporal_score(365.0) >= 0.0
