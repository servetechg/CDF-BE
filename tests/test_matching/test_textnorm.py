"""Docs/Plans/08 — shared text normalization for matching."""

from __future__ import annotations

from app.matching.textnorm import extract_entities, extract_hashtags, normalize_for_match


def test_strips_platform_boilerplate() -> None:
    """The exact example from the plan: boilerplate must not count as signal."""
    got = normalize_for_match(
        "Rick Astley - Never Gonna Give You Up (Official Video) (4K Remaster)"
    )
    assert got == "rick astley never gonna give you up"


def test_strips_emoji_hashtags_mentions_and_urls() -> None:
    got = normalize_for_match("Who would've thought? 🕺 #ricktok @friend https://x.com/a")
    assert got == "who would've thought"


def test_empty_and_none_are_empty_string() -> None:
    assert normalize_for_match(None) == ""
    assert normalize_for_match("") == ""
    assert normalize_for_match("   ") == ""


def test_normalization_is_lowercase_and_collapsed() -> None:
    assert normalize_for_match("  MULTIPLE   Spaces\tHERE  ") == "multiple spaces here"


def test_extract_hashtags() -> None:
    assert extract_hashtags("goal! #Ronaldo #WorldCup") == {"ronaldo", "worldcup"}
    assert extract_hashtags(None) == set()


def test_extract_entities_captures_proper_nouns_and_scorelines() -> None:
    got = extract_entities("Cristiano Ronaldo Goal | Portugal 2-1 Croatia | FIFA World Cup 2026")
    assert {"ronaldo", "portugal", "croatia", "fifa", "2-1", "2026"} <= got


def test_extract_entities_includes_hashtag_bodies() -> None:
    """A repost's `#Ronaldo` is exactly the identifying token we want, even
    though normalize_for_match strips hashtag markup for prose comparison."""
    got = extract_entities("scores again 🔥 #Ronaldo #WorldCup")
    assert "ronaldo" in got
    assert "worldcup" in got


def test_extract_entities_drops_generic_stopwords() -> None:
    got = extract_entities("The Best Video In The World")
    assert "the" not in got
    assert "video" not in got


def test_extract_entities_empty_input() -> None:
    assert extract_entities(None) == set()
    assert extract_entities("") == set()
