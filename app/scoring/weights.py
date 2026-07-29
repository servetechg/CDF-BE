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

# v3.0 — Docs/Plans/08. v2.0 above is FROZEN, never edited: a lead scored
# under it must still reproduce (§7.5).
#
# What changed and why: v2.0 put 70% of the weight on media signals that do
# not run yet, so live scores rode on five weak, un-normalized text signals.
# v3.0 keeps the media weights reserved (they still dominate the moment
# ffmpeg/fpcalc land and renormalization brings them in), and meaningfully
# re-tunes the cheap signals that actually decide every score today —
# including two that previously existed but were worth literally nothing.
WEIGHTS_V3_0: dict[str, float] = {
    # heavy media signals — unchanged, still dominate once they exist
    "audio_fp": 0.30,
    "tmk_pdqf": 0.25,
    "videohash": 0.15,
    # cheap signals — these carry every decision today
    "sound_match": 0.12,  # NEW: strongest cheap repost signal (was fetched, then discarded)
    "entity_overlap": 0.10,  # NEW: proper-noun overlap beats whole-string cosine
    "thumb_phash": 0.10,
    "title_cos": 0.08,
    "description_cos": 0.05,  # was computed and stored, but weighted 0
    "handle_jw": 0.05,
    "hashtag_jaccard": 0.04,  # was computed and stored, but weighted 0
    "duration": 0.03,
    "recency": 0.02,
}

WEIGHT_PRESETS: dict[str, dict[str, float]] = {
    "v2.0": WEIGHTS_V2_0,
    "v3.0": WEIGHTS_V3_0,
}
