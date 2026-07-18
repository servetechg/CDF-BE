"""Versioned weight presets; `SCORE_VERSION` lives here. See §7.5.

Retuning weights writes a NEW version — never mutates an old one. A lead
saved six months ago must still reproduce the score it was saved with.
"""

from __future__ import annotations

# name -> weight, for SCORE_VERSION "v2.0". Mirrors scoring/confidence.py.
WEIGHTS_V2_0: dict[str, float] = {
    "audio_fp": 0.30,
    "tmk_pdqf": 0.25,
    "videohash": 0.15,
    "thumb_phash": 0.10,
    "title_cos": 0.08,
    "handle_jw": 0.05,
    "duration": 0.04,
    "recency": 0.03,
}

WEIGHT_PRESETS: dict[str, dict[str, float]] = {
    "v2.0": WEIGHTS_V2_0,
}
