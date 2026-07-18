"""Thumbnail perceptual hash — signal 5. See §6.

`imagehash.phash`, DCT-based, 64-bit fingerprint. Compare the candidate's
thumbnail against EVERY source resolution and take the minimum Hamming
distance — that absorbs play-button overlays and aspect-ratio crops.

≤10 is a strong match. ≤14 is plausible. >20 is unrelated. A lone thumbnail
match can never produce high confidence alone (§7.4) — pHash false-positives
on unrelated images often enough that it needs a corroborating signal.
"""

from __future__ import annotations


def phash(image_bytes: bytes) -> str:
    raise NotImplementedError


def min_hamming_distance(candidate_hash: str, source_hashes: dict[str, str]) -> int:
    """`source_hashes` keyed by resolution (`maxresdefault`, `hqdefault`, ...)."""
    raise NotImplementedError
