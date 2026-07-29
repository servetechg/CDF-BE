"""Thumbnail perceptual hash — signal 5. See §6.

`imagehash.phash`, DCT-based, 64-bit fingerprint. Compare the candidate's
thumbnail against EVERY source resolution and take the minimum Hamming
distance — that absorbs play-button overlays and aspect-ratio crops.

≤10 is a strong match. ≤14 is plausible. >20 is unrelated. A lone thumbnail
match can never produce high confidence alone (§7.4) — pHash false-positives
on unrelated images often enough that it needs a corroborating signal.
"""

from __future__ import annotations

from io import BytesIO

import imagehash
from PIL import Image


def phash(image_bytes: bytes) -> str:
    return str(imagehash.phash(Image.open(BytesIO(image_bytes))))


def min_hamming_distance(candidate_hash: str, source_hashes: dict[str, str]) -> int:
    """`source_hashes` keyed by resolution (`maxresdefault`, `hqdefault`, ...).
    Compares against every resolution and takes the minimum — absorbs
    play-button overlays and aspect-ratio crops that would inflate the
    distance against any single resolution."""
    candidate = imagehash.hex_to_hash(candidate_hash)
    # ImageHash.__sub__ returns numpy.int64 (via np.count_nonzero), not a
    # native int — left un-cast, it flows into Evidence.thumb_hamming and
    # fails JSONB serialization ("Object of type int64 is not JSON
    # serializable") the moment it's persisted. Found live, not hypothetically.
    distances = [
        int(candidate - imagehash.hex_to_hash(h)) for h in source_hashes.values() if h
    ]
    if not distances:
        return 64  # no source hash to compare against — max distance, not a match
    return min(distances)
