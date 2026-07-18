"""Frame-sequence / videohash — signal 6, media path only. See §6.

One frame/second -> collage -> single 64-bit wavelet hash. Robust to resizing,
re-encoding, watermarking, stabilization, color shifts, frame-rate/aspect
changes, cropping, black bars. NOT robust to reversal or >10° rotation — a
documented limitation, not a bug, which is why we never rely on one signal.
"""

from __future__ import annotations


def compute_videohash(keyframe_paths: list[str]) -> str:
    raise NotImplementedError


def hamming_distance(a: str, b: str) -> int:
    raise NotImplementedError
