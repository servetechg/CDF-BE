"""Docs/Plans/07-db-persistence-and-scoring.md — cosine + shingle overlap.
Network-free: `cosine_similarity` takes already-computed vectors, it never
calls `ml.embeddings.embed()` itself.
"""

from __future__ import annotations

from app.matching.text import cosine_similarity, shingle_overlap


def test_cosine_similarity_identical_vectors_is_one() -> None:
    v = [1.0, 2.0, 3.0]
    assert cosine_similarity(v, v) == 1.0


def test_cosine_similarity_orthogonal_vectors_is_zero() -> None:
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0


def test_cosine_similarity_opposite_vectors_is_negative_one() -> None:
    assert cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == -1.0


def test_cosine_similarity_zero_vector_does_not_crash() -> None:
    assert cosine_similarity([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_shingle_overlap_identical_text_is_one() -> None:
    text = "never gonna give you up never gonna let you down"
    assert shingle_overlap(text, text) == 1.0


def test_shingle_overlap_unrelated_text_is_low() -> None:
    a = "never gonna give you up never gonna let you down"
    b = "roblox pressure gameplay with friends today"
    assert shingle_overlap(a, b) == 0.0


def test_shingle_overlap_empty_text_is_zero() -> None:
    assert shingle_overlap("", "something here") == 0.0
    assert shingle_overlap("something here", "") == 0.0
