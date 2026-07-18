"""Canonicalize + deduplicate candidate URLs. See
Docs/Plans/03-search-and-hydrate-pipeline.md.
"""

from __future__ import annotations

from app.discovery.dedupe import canonicalize_url, dedupe


def test_canonicalize_url_preserves_www() -> None:
    """Deliberately NOT stripped — some platforms' own endpoints (e.g.
    TikTok's oEmbed) reject the non-www form outright with a 400. A
    "canonical" URL that breaks its own downstream use isn't canonical."""
    assert (
        canonicalize_url("https://WWW.TikTok.com/@user/video/123/")
        == "https://www.tiktok.com/@user/video/123"
    )


def test_canonicalize_url_normalizes_scheme() -> None:
    assert (
        canonicalize_url("http://www.tiktok.com/@u/video/1")
        == "https://www.tiktok.com/@u/video/1"
    )


def test_canonicalize_url_strips_trailing_slash() -> None:
    assert (
        canonicalize_url("https://www.tiktok.com/@u/video/1/")
        == "https://www.tiktok.com/@u/video/1"
    )


def test_dedupe_removes_duplicates_after_canonicalization() -> None:
    urls = ["https://WWW.tiktok.com/@u/video/1", "https://www.tiktok.com/@u/video/1/"]
    assert dedupe(urls) == ["https://www.tiktok.com/@u/video/1"]


def test_dedupe_does_not_merge_www_and_non_www_hosts() -> None:
    """These are genuinely different netlocs — see test_canonicalize_url_preserves_www."""
    urls = ["https://tiktok.com/@u/video/1", "https://www.tiktok.com/@u/video/1"]
    assert dedupe(urls) == urls


def test_dedupe_preserves_order_of_first_occurrence() -> None:
    urls = ["https://www.tiktok.com/@a/video/1", "https://www.tiktok.com/@b/video/2"]
    assert dedupe(urls) == urls
