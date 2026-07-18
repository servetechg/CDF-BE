"""Handle / creator-name similarity — signal 2. See §6.

Three metrics: Jaro-Winkler (transpositions, shared prefixes), Levenshtein
ratio (insertions/deletions), Double Metaphone (sounds-alike spellings).
Weighted low (0.05) — generic names collide constantly, so this is
corroborating evidence, never decisive alone.
"""

from __future__ import annotations


def jaro_winkler(a: str, b: str) -> float:
    raise NotImplementedError


def levenshtein_ratio(a: str, b: str) -> float:
    raise NotImplementedError


def metaphone_match(a: str, b: str) -> bool:
    raise NotImplementedError
