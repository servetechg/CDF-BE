"""vPDQ + TMK+PDQF generation. See §8, step 5. Delegates the actual
comparison math to `matching/vpdq.py` and `matching/tmk.py` — this module only
generates the signatures from the extracted frames.
"""

from __future__ import annotations


def generate_vpdq(keyframe_paths: list[str]) -> bytes:
    raise NotImplementedError


def generate_tmk(video_path: str) -> bytes:
    raise NotImplementedError
