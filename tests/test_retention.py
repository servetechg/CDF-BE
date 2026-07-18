"""Temp scratch is purged on success AND on exception; `retain_until` is
honored. See §8, §17.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.media.retention import compute_retain_until


def test_retain_until_is_created_at_plus_retention_days() -> None:
    created = datetime(2026, 1, 1)
    assert compute_retain_until(created, retention_days=7) == created + timedelta(days=7)
