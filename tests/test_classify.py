"""Truth table over all six classifications, explicitly including "a
verified aggregator account must not come out as `official`". See §7.4, §17.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.skip(reason="classify() is a stub — Milestone 2B")


def test_verified_aggregator_is_never_official() -> None:
    raise NotImplementedError


def test_lone_thumbnail_match_caps_at_possible_repost() -> None:
    raise NotImplementedError


def test_thin_hydration_is_unknown_not_unrelated() -> None:
    raise NotImplementedError
