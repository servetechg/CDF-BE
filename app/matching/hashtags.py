"""Hashtag overlap — signal 3. See §6.

IDF-weighted Jaccard: `#fyp` tells you nothing, `#hokkaidosnowfestival2026`
tells you a great deal. Ubiquitous tags are neutralized by the IDF weighting,
not filtered by a hand-maintained blocklist.
"""

from __future__ import annotations


def idf_weighted_jaccard(
    source_tags: set[str], candidate_tags: set[str], idf: dict[str, float]
) -> float:
    raise NotImplementedError
