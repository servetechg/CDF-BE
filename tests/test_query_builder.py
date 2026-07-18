"""§5.2 — the ranked battery, capped queries per platform, `#fyp` excluded."""

from __future__ import annotations

from app.discovery.query_builder import PLATFORM_DOMAINS, _dork, build_query_battery
from app.discovery.source_signals import SourceSignals


def test_battery_covers_all_platforms() -> None:
    sig = SourceSignals(title_clean="a cabin in the woods", channel_name="Marcus Builds")
    battery = build_query_battery(sig)
    assert set(battery.keys()) == set(PLATFORM_DOMAINS.keys())


def test_battery_uses_whatever_rare_hashtags_it_is_given() -> None:
    """`build_query_battery`/`_dork` have no hashtag-frequency knowledge —
    the "never #fyp" guarantee (§5.2) is enforced upstream, by IDF-ranking
    at signal-computation time (`compute_source_signals`, still a stub).
    A caller that hands this function an ubiquitous tag gets it searched;
    that's this layer working correctly, not a bug."""
    sig = SourceSignals(rare_hashtags=["hokkaidosnowfestival2026"])
    battery = build_query_battery(sig)
    assert any("hokkaidosnowfestival2026" in q for q in battery["tiktok"])


def test_dork_skips_empty_terms_and_caps() -> None:
    out = _dork(["", "  ", "real term", "another"], ["tiktok.com"], cap=1)
    assert out == ["(site:tiktok.com) real term"]


def test_dork_deduplicates_terms() -> None:
    out = _dork(["same", "same", "different"], ["tiktok.com"], cap=10)
    assert out == ["(site:tiktok.com) same", "(site:tiktok.com) different"]
