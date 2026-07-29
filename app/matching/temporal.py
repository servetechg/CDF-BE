"""Temporal signals — signal 4. See §6.

Publish date: a genuine repost happens at or after the source. Small negative
deltas are fine (cross-posting, timezones); a large negative delta is strong
evidence this isn't a repost of THIS video.

Duration: ±2s means "the whole video" (re-encodes trim a second). Much
shorter means a clip — still a finding, but signal #7 (vPDQ) is what confirms it.
"""

from __future__ import annotations


def duration_score(dur_delta_seconds: float) -> float:
    """1.0 within re-encode tolerance (±2s), 0.0 once it's clearly a clip
    (>=60s shorter/longer), linear in between."""
    d = abs(dur_delta_seconds)
    if d <= 2:
        return 1.0
    if d >= 60:
        return 0.0
    return 1.0 - (d - 2) / 58


def temporal_score(date_delta_days: float) -> float:
    """`date_delta_days` = candidate publish date minus source publish date.
    A repost posted well BEFORE the source can't be a repost of it (0.0,
    beyond a small tolerance for timezone/cross-posting slop). Full score for
    anything posted at or soon after the source; decays slowly beyond that —
    a repost can surface long after the original without being less real."""
    if date_delta_days < -7:
        return 0.0
    if date_delta_days <= 30:
        return 1.0
    return max(0.0, 1.0 - (date_delta_days - 30) / 335)
