"""The orchestrated run. Only imported by `workers/media.py` — never by `api`
or the default `worker`. See §8's nine steps; `workers/tasks/analyze_media.py`
is the arq entrypoint that calls into this.
"""

from __future__ import annotations

import uuid


async def run_pipeline(media_asset_id: uuid.UUID) -> None:
    """DOWNLOAD -> PROBE -> EXTRACT -> HASH -> SIGNATURES -> AUDIO -> OCR ->
    TRANSCRIBE -> PERSIST -> CLEANUP. Temp files are deleted on success AND on
    failure — non-negotiable (§8, retention)."""
    raise NotImplementedError
