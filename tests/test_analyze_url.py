"""Integration against a real Redis (testcontainers): enqueue idempotency,
retry, dead-letter, and the concurrency of steps 6-8. See §11, §17.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.skip(reason="analyze_url is a stub — Milestone 3")


async def test_enqueue_is_idempotent_on_job_id() -> None:
    raise NotImplementedError


async def test_crashed_job_is_safe_to_rerun() -> None:
    raise NotImplementedError
