"""Per-keyframe pHash, aggregate videohash. See §8, step 4."""

from __future__ import annotations


def hash_keyframes(keyframe_paths: list[str]) -> list[str]:
    raise NotImplementedError


def aggregate_videohash(keyframe_hashes: list[str]) -> str:
    raise NotImplementedError
