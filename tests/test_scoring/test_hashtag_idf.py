"""`build_hashtag_idf` — corpus-derived hashtag IDF over one run's candidate
captions (Docs/Plans/09). Replaces the previously-inert `idf={}` that made
`idf_weighted_jaccard` degenerate to plain unweighted Jaccard.
"""

from __future__ import annotations

import math

from app.pipeline.orchestrator import build_hashtag_idf


def test_returns_empty_below_corpus_floor() -> None:
    """Fewer than 20 captions is too small a sample to trust — falls back to
    `idf_weighted_jaccard`'s uniform `_DEFAULT_IDF` instead."""
    captions = ["clip #shared" for _ in range(19)]
    assert build_hashtag_idf(captions) == {}


def test_ubiquitous_tag_gets_near_zero_weight() -> None:
    """A tag present in every caption (like #fyp) tells you nothing —
    log(n/n) == 0."""
    captions = [f"clip {i} #fyp" for i in range(25)]
    idf = build_hashtag_idf(captions)
    assert idf["fyp"] == 0.0


def test_rare_tag_gets_the_highest_weight() -> None:
    captions = [f"clip {i} #fyp" for i in range(24)] + ["clip 24 #fyp #rarehashtag2026"]
    idf = build_hashtag_idf(captions)
    assert idf["rarehashtag2026"] > idf["fyp"]
    n = 25
    assert idf["rarehashtag2026"] == math.log(n / 1)


def test_ignores_none_and_empty_captions() -> None:
    captions: list[str | None] = [None, "", "clip #tag"] * 10
    idf = build_hashtag_idf(captions)
    # Only 10 non-empty docs (below the 20-doc floor) -> falls back to {}.
    assert idf == {}


def test_none_and_empty_captions_dont_count_toward_corpus_size() -> None:
    real_captions = [f"clip {i} #tag" for i in range(20)]
    noise: list[str | None] = [None, ""] * 5
    idf = build_hashtag_idf(noise + real_captions)
    assert "tag" in idf
    assert idf["tag"] == 0.0  # present in all 20 real docs
