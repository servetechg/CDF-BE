"""Scheduled retention cleanup. Processed artifacts default to a 7-day TTL
(`MEDIA_RETENTION_DAYS`); this job removes anything past `retain_until`.
See `media.retention` and §8.
"""

from __future__ import annotations


async def purge_expired_media(ctx: dict) -> None:
    raise NotImplementedError
