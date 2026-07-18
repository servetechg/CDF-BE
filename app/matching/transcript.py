"""Transcript similarity — signal 10, media path only. See §6.

Two comparisons: embedding cosine (same meaning) and longest-common-
subsequence over normalized tokens (same words, same order). Dropped, never
zeroed, when a video has no speech (§7.3) — a music-only video isn't a worse
match, it's a video where this signal has nothing to say.
"""

from __future__ import annotations


def embedding_cosine(source_embedding: list[float], candidate_embedding: list[float]) -> float:
    raise NotImplementedError


def lcs_ratio(source_tokens: list[str], candidate_tokens: list[str]) -> float:
    raise NotImplementedError
