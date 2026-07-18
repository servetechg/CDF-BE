"""Temp always deleted; processed artifacts get a 7-day TTL. See §8.

`workers/tasks/purge_media.py` is the arq job that calls into this on a
schedule; this module has no scheduling logic of its own.
"""

from __future__ import annotations

from datetime import datetime


def compute_retain_until(created_at: datetime, retention_days: int) -> datetime:
    from datetime import timedelta

    return created_at + timedelta(days=retention_days)


async def purge_expired() -> int:
    """Deletes `processed/{asset}/` for every `media_assets` row past
    `retain_until`. Returns the count purged."""
    raise NotImplementedError
