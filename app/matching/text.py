"""Text similarity — signal 1. See §6.

MiniLM (`sentence-transformers/all-MiniLM-L6-v2`) cosine similarity of source
title vs. candidate caption, alongside a TF-IDF shingle overlap (embeddings
miss exact rare-phrase matches). ≥0.6 is meaningful, ≥0.8 is strong.
"""

from __future__ import annotations


def cosine_similarity(source_embedding: list[float], candidate_embedding: list[float]) -> float:
    raise NotImplementedError


def shingle_overlap(source_text: str, candidate_text: str) -> float:
    raise NotImplementedError
