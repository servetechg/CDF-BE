"""Docs/Plans/08 — `build_source_signals()` must populate the fields the
oEmbed-only path leaves permanently empty.

This is the highest-leverage fix in Plan 08: `distinctive_phrase`,
`noun_chunks` and `rare_hashtags` were declared on `SourceSignals` but never
filled, so two of the six query slots always skipped and the battery
degenerated to "whole title as an exact phrase" + "bare channel handle".
"""

from __future__ import annotations

from app.discovery.source_signals import build_source_signals

_INFO = {
    "id": "abc123",
    "title": "Cristiano Ronaldo Goal | Portugal 2-1 Croatia | FIFA World Cup 2026",
    "uploader": "FIFA",
    "description": (
        "Cristiano Ronaldo scores a stunning free kick against Croatia.\n"
        "Subscribe to FIFA: https://youtube.com/fifa\n"
        "#WorldCup2026 #Ronaldo #fyp"
    ),
    "tags": ["world cup 2026", "ronaldo", "fyp", "football highlights"],
    "duration": 120,
    "timestamp": 1700000000,
}


def test_populates_the_previously_empty_fields() -> None:
    signals = build_source_signals(_INFO)
    assert signals.noun_chunks, "noun_chunks was empty — the core Plan 08 bug"
    assert signals.distinctive_phrase, "distinctive_phrase was empty"
    assert signals.rare_hashtags, "rare_hashtags was empty"


def test_noun_chunks_capture_the_identifying_entities() -> None:
    chunks = " ".join(build_source_signals(_INFO).noun_chunks).lower()
    assert "ronaldo" in chunks
    assert "portugal" in chunks or "croatia" in chunks or "fifa" in chunks


def test_rare_hashtags_exclude_junk_tags() -> None:
    """The '#fyp guarantee' (§5.2) — ubiquitous tags identify nothing."""
    tags = build_source_signals(_INFO).rare_hashtags
    assert "fyp" not in tags
    assert any("ronaldo" in t or "world cup" in t or "worldcup" in t for t in tags)


def test_carries_over_the_basics() -> None:
    signals = build_source_signals(_INFO)
    assert signals.channel_name == "FIFA"
    assert signals.duration_seconds == 120
    assert signals.published_at is not None
    assert "fifa" in signals.handle_guesses


def test_upload_date_fallback_when_no_timestamp() -> None:
    info = {**_INFO, "timestamp": None, "upload_date": "20240115"}
    assert (build_source_signals(info).published_at or "").startswith("2024-01-15")


def test_handles_sparse_metadata_without_crashing() -> None:
    """A video with only a title must still produce usable signals."""
    signals = build_source_signals({"id": "x", "title": "Some Video Title"})
    assert signals.title_clean == "Some Video Title"
    assert signals.distinctive_phrase == ""  # nothing to draw from, correctly empty
    assert signals.rare_hashtags == []


def test_handles_completely_empty_info() -> None:
    signals = build_source_signals({})
    assert signals.title_clean == ""
    assert signals.channel_name == ""
    assert signals.handle_guesses == []
