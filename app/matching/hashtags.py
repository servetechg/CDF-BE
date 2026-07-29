"""Hashtag overlap — signal 3. See §6.

IDF-weighted Jaccard: `#fyp` tells you nothing, `#hokkaidosnowfestival2026`
tells you a great deal. Ubiquitous tags are neutralized by the IDF weighting,
not filtered by a hand-maintained blocklist.
"""

from __future__ import annotations

# Fallback weight for a tag with no IDF entry — treated as moderately rare
# (better than the near-zero weight ubiquitous tags like #fyp should carry
# once they're actually present in the IDF table).
_DEFAULT_IDF = 1.0


def idf_weighted_jaccard(
    source_tags: set[str], candidate_tags: set[str], idf: dict[str, float]
) -> float:
    """Weighted Jaccard: intersection/union weight-summed by IDF instead of
    counted — a shared rare tag counts far more than a shared ubiquitous one,
    so `#fyp` overlapping contributes almost nothing while a shared
    `#hokkaidosnowfestival2026` carries the comparison."""
    union = source_tags | candidate_tags
    if not union:
        return 0.0
    intersection = source_tags & candidate_tags
    union_weight = sum(idf.get(t, _DEFAULT_IDF) for t in union)
    if union_weight == 0.0:
        return 0.0
    intersection_weight = sum(idf.get(t, _DEFAULT_IDF) for t in intersection)
    return intersection_weight / union_weight
