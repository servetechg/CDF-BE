"""The deep media pipeline entrypoint. Runs on `media-worker` only. See §8.

    1. DOWNLOAD    fetch bytes to tmp/{asset}/          (size-capped, default 500 MB)
    2. PROBE       ffprobe -> container, codec, duration, resolution
    3. EXTRACT     keyframes @ 1fps, 16kHz mono PCM WAV, thumbnails at N% marks
    4. HASH        pHash every keyframe -> aggregate 64-bit videohash
    5. SIGNATURES  vPDQ (clips) + TMK+PDQF (whole-video re-uploads)
    6. AUDIO       fpcalc -> Chromaprint fingerprint -> INSERT into audio_fingerprints
    7. OCR         PaddleOCR on sampled frames -> {text, bbox, t_start, t_end}
    8. TRANSCRIBE  faster-whisper (loaded lazily, ONLY in this process)
    9. PERSIST     write media_assets + evidence_items -> re-score affected candidates
       CLEANUP     tmp/{asset}/ deleted immediately — on success AND on failure

Refuses to start without a stored consent record — `media_assets.consent` is
`NOT NULL`, and this is a hard stop, not a warning.
"""

from __future__ import annotations

import uuid


async def analyze_media(ctx: dict, media_asset_id: uuid.UUID) -> None:
    raise NotImplementedError
