"""§5.2 — the ranked battery, capped queries per platform, `#fyp` excluded."""

from __future__ import annotations

import pytest
from app.discovery.query_builder import PLATFORM_DOMAINS, build_query_battery
from app.discovery.source_signals import SourceSignals


@pytest.mark.skip(reason="query_builder._dork is a stub — Milestone 2")
def test_battery_covers_all_platforms() -> None:
    sig = SourceSignals(title_clean="a cabin in the woods", channel_name="Marcus Builds")
    battery = build_query_battery(sig)
    assert set(battery.keys()) == set(PLATFORM_DOMAINS.keys())


@pytest.mark.skip(reason="query_builder._dork is a stub — Milestone 2")
def test_never_searches_fyp() -> None:
    sig = SourceSignals(rare_hashtags=["fyp", "viral"])
    battery = build_query_battery(sig)
    for queries in battery.values():
        assert not any("fyp" in q or "viral" in q for q in queries)
