"""Serper exhausted -> Brave; Brave exhausted -> SearXNG; everything
exhausted -> `[]` and `rate_limited`, never a crash. See §5.3 and §17.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.skip(reason="SERP backends are stubbed — Milestone 3")


async def test_falls_through_serper_to_brave() -> None:
    raise NotImplementedError


async def test_falls_through_to_searxng() -> None:
    raise NotImplementedError


async def test_all_exhausted_returns_empty_not_a_crash() -> None:
    raise NotImplementedError
