"""THE MAIN JOB — orchestrates everything in §11 of the design doc.

    1. job -> running; create provider_runs for youtube / facebook / instagram / tiktok
    2. YouTube: videos.list + channels.list (2 quota units) -> source_videos, raw_observations
    3. Download every thumbnail resolution -> object storage
    4. Transcript: transcript-api -> yt-dlp -> none  (record transcript_source either way)
    5. Compute source signals -> cache in Redis, 24h
       ── steps 6-8 run CONCURRENTLY, three platforms at once ──
    6. Build the query battery per platform
    7. Search (Serper -> Brave -> SearXNG), collect + dedupe candidate URLs
    8. Hydrate each URL (oEmbed -> HTML -> yt-dlp -> thin)
    9. Write candidates + raw_observations; close out provider_runs
   10. Score every candidate -> confidence, opportunity, classification
   11. Write evidence_items, match_scores, opportunity_scores; job -> succeeded | partial

Idempotent: every write is an upsert. Enqueued with `_job_id=f"analysis:{job_id}"`
so a duplicate enqueue is a no-op, and arq re-running a crashed job is safe.
"""

from __future__ import annotations

import uuid


async def analyze_url(ctx: dict, job_id: uuid.UUID) -> None:
    raise NotImplementedError
