"""Duration gate -> SimHash prefilter -> exact bit-error-rate. Critically:
assert the prefilter never discards a true positive. See §8, §17.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.skip(reason="audio index lookup is a stub — Milestone 4")


async def test_duration_gate_excludes_far_off_durations() -> None:
    raise NotImplementedError


async def test_simhash_prefilter_never_discards_a_true_positive() -> None:
    raise NotImplementedError
