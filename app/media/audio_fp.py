"""`fpcalc` -> `audio_fingerprints`. See §8, step 6.

Chromaprint's own source is MIT, but as distributed with FFmpeg it should be
treated as LGPL 2.1. `fpcalc` needs the FFmpeg binary already in the media image.
"""

from __future__ import annotations


async def fingerprint(wav_path: str) -> tuple[list[int], float]:
    """Returns `(fingerprint_raw, duration_seconds)`."""
    raise NotImplementedError
