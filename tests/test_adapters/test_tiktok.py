"""Contract test against a recorded TikTok oEmbed payload. Every adapter
returns the same `RawObservation` shape or raises a typed error. See §17.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.skip(reason="tiktok adapter is a stub — Milestone 3")


async def test_hydrate_returns_raw_observation_shape() -> None:
    raise NotImplementedError
