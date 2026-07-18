"""vPDQ — signal 7 (clip / subsequence matching), media path only. See §6.

Meta's open-source video-matching tool (BSD, `facebook/ThreatExchange`,
2019). Hashes each frame individually and matches on the fraction of frames
shared — catches a reaction video, a compilation, or a clip lifted from a
longer upload. Complements TMK+PDQF, which needs matching durations.
"""

from __future__ import annotations


def compute_vpdq(video_path: str) -> bytes:
    raise NotImplementedError


def match_fraction(source_vpdq: bytes, candidate_vpdq: bytes) -> float:
    raise NotImplementedError
