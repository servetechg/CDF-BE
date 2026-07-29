"""THE MAIN JOB — orchestrates everything in §11 of the design doc.

Delegates entirely to `app.pipeline.orchestrator.run_analysis` (see
Docs/Plans/07-db-persistence-and-scoring.md), which does the real work:
source video -> analysis_jobs -> search/dedupe -> download-all-capped ->
hydrate -> evidence -> score/classify/opportunity, one DB transaction per job.

NOTE on the signature: the original design (§11, §10 REST routes) assumed a
caller (`POST /api/analyses`) creates the `analysis_jobs` row first and
enqueues just its id. Those routers are still stubs (out of scope for
Docs/Plans/07 — see its "Out of scope" section), so there is no code path
that pre-creates a job today. `run_analysis` creates the job itself as part
of the pipeline, so this task takes the YouTube URL directly and returns the
job id it created; once `routers/analyses.py` is implemented, wire it to
enqueue this task by URL (or add a job_id-taking variant that reads the
target URL back off an already-created job row) rather than changing this.
"""

from __future__ import annotations

import uuid

from app.db import get_session
from app.infra.logging import configure_logging
from app.pipeline.orchestrator import run_analysis


async def analyze_url(
    ctx: dict, youtube_url: str, resume_run_id: str | None = None
) -> uuid.UUID:
    """`resume_run_id` (Docs/Plans/09): re-enter an existing `analysis_runs`
    row and finish whatever stage(s) it hadn't completed — search/discover are
    skipped (already durable), hydrate/download/score each pick up wherever
    they left off. A ~500-candidate run can take 45-90 minutes; see
    `WorkerSettings.job_timeout` in `app.workers.main`."""
    configure_logging()
    async with get_session() as session:
        job_id = await run_analysis(
            session, youtube_url=youtube_url,
            resume_run_id=uuid.UUID(resume_run_id) if resume_run_id else None,
        )
        await session.commit()
        return job_id
