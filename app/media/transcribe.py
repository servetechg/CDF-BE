"""faster-whisper. See §8, step 8.

Loaded ONLY in `media-worker` — lazily, on first job, never at container
startup. A CTranslate2 reimplementation, "up to 4x faster than
openai/whisper for the same accuracy while using less memory." Falls back to
`whisper.cpp` on CPU-only hosts with no GPU.
"""

from __future__ import annotations

_model = None  # loaded lazily; never at import time


async def transcribe(wav_path: str) -> str:
    raise NotImplementedError
