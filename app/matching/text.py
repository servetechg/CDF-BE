"""Text similarity — signal 1. See §6.

MiniLM (`sentence-transformers/all-MiniLM-L6-v2`) cosine similarity of source
title vs. candidate caption, alongside a TF-IDF shingle overlap (embeddings
miss exact rare-phrase matches). ≥0.6 is meaningful, ≥0.8 is strong.
"""

from __future__ import annotations

import re

import numpy as np

_WORD_RE = re.compile(r"[a-z0-9]+")


def cosine_similarity(source_embedding: list[float], candidate_embedding: list[float]) -> float:
    """`ml.embeddings.embed()` does not pre-normalize, so this divides by the
    norms explicitly rather than assuming a dot product is enough."""
    a = np.asarray(source_embedding, dtype=np.float64)
    b = np.asarray(candidate_embedding, dtype=np.float64)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def _word_shingles(text: str, k: int = 3) -> set[str]:
    words = _WORD_RE.findall(text.lower())
    if len(words) < k:
        return set(words)
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


def shingle_overlap(source_text: str, candidate_text: str) -> float:
    """Word-trigram Jaccard overlap — catches exact rare-phrase matches that
    an embedding's semantic similarity can wash out (§6)."""
    a, b = _word_shingles(source_text), _word_shingles(candidate_text)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)
