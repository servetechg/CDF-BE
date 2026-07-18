"""TMK+PDQF — signal 7 (whole-video re-upload), media path only. See §6.

Meta's open-source tool. Fixed 256 KB signature per video. Two-phase match:
fast cosine on a ~1 KB level-1 feature filters the field, then a precise
cosine on the 256 KB level-2 feature confirms. Match threshold: 0.7.
Optimized for videos of the same length — vPDQ covers what this misses.
"""

from __future__ import annotations


def compute_tmk_signature(video_path: str) -> bytes:
    raise NotImplementedError


def cosine_match(source_sig: bytes, candidate_sig: bytes) -> float:
    raise NotImplementedError
