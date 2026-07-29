"""Docs/Plans/07-db-persistence-and-scoring.md — IDF-weighted hashtag Jaccard."""

from __future__ import annotations

from app.matching.hashtags import idf_weighted_jaccard


def test_identical_tag_sets_is_one() -> None:
    tags = {"nevergonnagiveyouup", "rickastley"}
    assert idf_weighted_jaccard(tags, tags, idf={}) == 1.0


def test_disjoint_tag_sets_is_zero() -> None:
    a = {"nevergonnagiveyouup"}
    b = {"roblox"}
    assert idf_weighted_jaccard(a, b, idf={}) == 0.0


def test_empty_sets_is_zero_not_a_crash() -> None:
    assert idf_weighted_jaccard(set(), set(), idf={}) == 0.0


def test_a_shared_rare_tag_outweighs_a_shared_ubiquitous_one() -> None:
    idf = {"fyp": 0.01, "hokkaidosnowfestival2026": 5.0}
    ubiquitous_only = idf_weighted_jaccard({"fyp"}, {"fyp", "other"}, idf)
    rare_shared = idf_weighted_jaccard(
        {"hokkaidosnowfestival2026"}, {"hokkaidosnowfestival2026", "other"}, idf
    )
    assert rare_shared > ubiquitous_only
