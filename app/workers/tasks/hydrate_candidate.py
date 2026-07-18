"""Single-URL enrichment — used for manual entry and per-candidate retries.

Runs the same hydration ladder as step 8 of `analyze_url` (oEmbed -> HTML ->
yt-dlp -> thin) but for exactly one URL, outside the batch job.
"""

from __future__ import annotations

import uuid


async def hydrate_candidate(ctx: dict, candidate_id: uuid.UUID) -> None:
    raise NotImplementedError
