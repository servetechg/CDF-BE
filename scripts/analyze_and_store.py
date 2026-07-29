#!/usr/bin/env python3
"""Given a YouTube URL, run the full DB-backed analysis pipeline — pull the
source video's complete details, search 5 Gemini/rule-based queries against
SearXNG (paginated to ~100 results each), discover/dedupe every real TikTok
video URL found (up to the cap, ~500), download every one, hydrate, compute
the signals computable today, and score/classify/rank them — with every step
persisted to Postgres. See Docs/Plans/09-scale-discovery-and-persistence.md
(and the original design, Docs/Plans/07-db-persistence-and-scoring.md).

Unlike `scripts/search_and_hydrate.py` (prints JSON, persists nothing), this
is the trackable path: every run leaves a real `analysis_runs` row, every
candidate a real `candidate_videos` row, every downloaded file a real
`downloaded_videos` row with its storage key + content hash, every sub-score
a real `match_signals` row.

A ~500-candidate run takes 45-90 minutes. If interrupted (Ctrl-C, crash), the
run's `candidate_videos.pipeline_state` records exactly what's left to do —
resume with `--resume <run_id>` instead of starting over.

    uv run python scripts/analyze_and_store.py <youtube_url>
    uv run python scripts/analyze_and_store.py <youtube_url> --no-download
    uv run python scripts/analyze_and_store.py <youtube_url> --resume <run_id>
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from uuid import uuid4

from app import database_models as m
from app.db import get_session
from app.infra.logging import bind_run, configure_logging, get_logger
from app.pipeline.orchestrator import run_analysis
from sqlalchemy import func, select

log = get_logger(__name__)


async def _print_summary(run_id: uuid.UUID) -> int:
    async with get_session() as session:
        run = await session.get(m.AnalysisRun, run_id)
        if run is None:
            print(f"error: run {run_id} not found after commit")
            return 1

        # No joins needed for scores — confidence/opportunity live right on
        # the candidate row (folded scores); the download's storage key is
        # one hop away.
        rows = (
            await session.execute(
                select(
                    m.CandidateVideo.video_url,
                    m.CandidateVideo.classification,
                    m.CandidateVideo.confidence,
                    m.CandidateVideo.opportunity,
                    m.CandidateVideo.view_count,
                    m.CandidateVideo.like_count,
                    m.CandidateVideo.pipeline_state,
                    m.DownloadedVideo.storage_key,
                )
                .outerjoin(
                    m.DownloadedVideo,
                    m.DownloadedVideo.candidate_video_id == m.CandidateVideo.id,
                )
                .where(m.CandidateVideo.analysis_run_id == run_id)
                .order_by(
                    m.CandidateVideo.confidence.desc().nulls_last(),
                    m.CandidateVideo.opportunity.desc().nulls_last(),
                )
            )
        ).all()

        state_counts = (
            await session.execute(
                select(m.CandidateVideo.pipeline_state, func.count())
                .where(m.CandidateVideo.analysis_run_id == run_id)
                .group_by(m.CandidateVideo.pipeline_state)
            )
        ).all()

    print(f"\nrun: {run_id}  status: {run.status}\n")
    if state_counts:
        print("by stage: " + ", ".join(f"{state}={count}" for state, count in state_counts))
    if not rows:
        print("no candidates.")
        return 0

    header = (
        f"{'conf':>5}  {'opp':>5}  {'views':>10}  {'likes':>9}  "
        f"{'classification':<18}  {'state':<16}  {'dl':<4}  url"
    )
    print(header)
    print("-" * len(header))
    for url, classification, confidence, opportunity, views, likes, state, storage_key in rows:
        conf = "-" if confidence is None else str(confidence)
        opp = "-" if opportunity is None else str(opportunity)
        v = "-" if views is None else str(views)
        lk = "-" if likes is None else str(likes)
        print(
            f"{conf:>5}  {opp:>5}  {v:>10}  {lk:>9}  {classification:<18}  "
            f"{state:<16}  {'yes' if storage_key else 'no':<4}  {url}"
        )
    return 0


def main() -> int:
    configure_logging()
    bind_run(uuid4().hex[:12])

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("youtube_url", help="the source YouTube video URL")
    parser.add_argument(
        "--no-download",
        action="store_true",
        help="skip downloading candidate video files (still hydrates + scores them)",
    )
    parser.add_argument(
        "--resume",
        metavar="RUN_ID",
        help="resume an existing analysis_runs id instead of starting a new run "
        "(search/discover are skipped — already durable; hydrate/download/score "
        "each pick up wherever they left off)",
    )
    args = parser.parse_args()

    async def _run() -> uuid.UUID:
        async with get_session() as session:
            run_id = await run_analysis(
                session, youtube_url=args.youtube_url,
                download_candidates=not args.no_download,
                resume_run_id=uuid.UUID(args.resume) if args.resume else None,
            )
            await session.commit()
            return run_id

    run_id = asyncio.run(_run())
    return asyncio.run(_print_summary(run_id))


if __name__ == "__main__":
    sys.exit(main())
