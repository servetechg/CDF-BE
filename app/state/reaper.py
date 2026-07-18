"""Rescues jobs stuck in `running`. See §5.5.

A heartbeat plus this reaper sweeps rows stuck in `running` — a crashed
worker must not leave a job hanging forever. Transitions a stuck
`provider_runs` row to `failed` after a heartbeat timeout.
"""

from __future__ import annotations

HEARTBEAT_TIMEOUT_SECONDS = 300


async def reap_stuck_provider_runs() -> int:
    """Returns the count of rows transitioned to `failed`."""
    raise NotImplementedError
