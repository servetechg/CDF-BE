"""A fixture MP4 produces a deterministic videohash within tolerance; a
re-encoded copy stays within Hamming ≤2; OCR and transcript golden files.
See §8, §17.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.skip(reason="media pipeline is a stub — Milestone 4")


async def test_videohash_is_deterministic_for_a_fixture() -> None:
    raise NotImplementedError


async def test_reencoded_copy_stays_within_hamming_tolerance() -> None:
    raise NotImplementedError
