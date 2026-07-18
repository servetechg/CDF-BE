"""Redis token buckets for outbound calls (YouTube, search backends,
platform hydration). Every rate-limitable client goes through this — no
per-adapter ad-hoc sleeping.
"""

from __future__ import annotations


class TokenBucket:
    def __init__(self, key: str, capacity: int, refill_per_second: float) -> None:
        self.key = key
        self.capacity = capacity
        self.refill_per_second = refill_per_second

    async def acquire(self, cost: int = 1) -> bool:
        raise NotImplementedError
