"""Temporal signals — signal 4. See §6.

Publish date: a genuine repost happens at or after the source. Small negative
deltas are fine (cross-posting, timezones); a large negative delta is strong
evidence this isn't a repost of THIS video.

Duration: ±2s means "the whole video" (re-encodes trim a second). Much
shorter means a clip — still a finding, but signal #7 (vPDQ) is what confirms it.
"""

from __future__ import annotations


def temporal_score(date_delta_days: float) -> float:
    raise NotImplementedError


def duration_score(dur_delta_seconds: float) -> float:
    raise NotImplementedError
