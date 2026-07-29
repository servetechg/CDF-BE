"""Handle / creator-name similarity — signal 2. See §6.

Three metrics: Jaro-Winkler (transpositions, shared prefixes), Levenshtein
ratio (insertions/deletions), Double Metaphone (sounds-alike spellings).
Weighted low (0.05) — generic names collide constantly, so this is
corroborating evidence, never decisive alone.
"""

from __future__ import annotations

from metaphone import doublemetaphone
from rapidfuzz.distance import JaroWinkler, Levenshtein


def jaro_winkler(a: str, b: str) -> float:
    return JaroWinkler.normalized_similarity(a, b)


def levenshtein_ratio(a: str, b: str) -> float:
    return Levenshtein.normalized_similarity(a, b)


def metaphone_match(a: str, b: str) -> bool:
    """True if either double-metaphone code (primary/alternate) matches —
    catches sounds-alike spellings (`rickastley` vs `rickastly`)."""
    a_codes = set(doublemetaphone(a))
    b_codes = set(doublemetaphone(b))
    a_codes.discard("")
    b_codes.discard("")
    return bool(a_codes & b_codes)
