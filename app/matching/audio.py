"""Audio fingerprinting — signal 8, THE STRONGEST SIGNAL. Media path only.
See §6 and §8.

Chromaprint (`fpcalc`) over extracted audio, looked up in our own local
Postgres `audio_fingerprints` index. No AcoustID, no MusicBrainz, no external
service. Highest weight (0.30) — audio survives almost every visual edit,
and TikTok reposts in particular almost always keep the original audio.

Lookup is a three-stage funnel, each stage cheap and discarding most of the
field: duration gate -> SimHash prefilter -> exact offset-tolerant compare.
"""

from __future__ import annotations


async def lookup(fingerprint: list[int], duration_seconds: float) -> bool:
    """Returns True iff a matching fingerprint exists in the local index."""
    raise NotImplementedError
