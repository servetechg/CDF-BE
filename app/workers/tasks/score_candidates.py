"""Re-score candidates from data ALREADY in Postgres — no network calls (§3,
rule 2). Useful after a weight/classification change, or once the media
pipeline adds signals to `hydrated_metadata` later, without re-searching or
re-downloading anything.

Because this must stay network-free, thumbnail comparison is skipped here —
`orchestrator.build_evidence` needs a pre-computed pHash for that, and hashing
requires fetching the image over HTTP, which only the live pipeline
(`app.pipeline.orchestrator.run_analysis`) does. A missing thumb_hamming is a
correctly-handled "not computed" signal (renormalized away), not a bug.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import database_models as m
from app.db import get_session
from app.discovery.source_signals import handle_guesses as compute_handle_guesses
from app.infra.logging import get_logger
from app.pipeline.orchestrator import (
    _source_info_from_row,
    _write_scores,
    build_evidence,
    persist_evidence,
)
from app.platforms.base import RawObservation

log = get_logger(__name__)


async def _rescore_one(
    session: AsyncSession, candidate: m.CandidateVideo, video: m.YoutubeVideo
) -> None:
    assert candidate.hydrated_metadata is not None  # caller already checked this
    obs = RawObservation(**candidate.hydrated_metadata)
    # Network-free re-derivation of the same cross-platform handle guesses
    # `discovery/source_signals.py` computes live — pure function of the
    # channel's display name, no oEmbed round-trip needed. No run corpus is
    # available for hashtag IDF here (arbitrary candidate ids, maybe spanning
    # runs), so `build_evidence` falls back to its uniform default weighting.
    guesses = compute_handle_guesses(video.channel_title or "")
    ev = build_evidence(_source_info_from_row(video), obs, handle_guesses=guesses)
    await persist_evidence(session, candidate.id, ev)
    score, cls_value = await _write_scores(session, candidate.id, guesses, obs, ev)
    log.info(
        "candidate.rescored.db", candidate_video_id=str(candidate.id),
        confidence=score.value, classification=cls_value,
    )


async def score_candidates(ctx: dict, candidate_video_ids: list[uuid.UUID]) -> None:
    async with get_session() as session:
        for candidate_id in candidate_video_ids:
            candidate = await session.get(m.CandidateVideo, candidate_id)
            if candidate is None or not candidate.hydrated_metadata:
                log.warning("score_candidates.skip", candidate_video_id=str(candidate_id))
                continue
            video = (
                await session.execute(
                    select(m.YoutubeVideo).where(
                        m.YoutubeVideo.id == candidate.youtube_video_id
                    )
                )
            ).scalar_one_or_none()
            if video is None:
                log.warning("score_candidates.skip_no_source", candidate_video_id=str(candidate_id))
                continue

            try:
                # SAVEPOINT — one candidate's failure must not poison the
                # session for every candidate after it in the batch. See the
                # matching comment in app.pipeline.orchestrator.run_analysis.
                async with session.begin_nested():
                    await _rescore_one(session, candidate, video)
            except Exception as exc:
                log.error(
                    "candidate.rescore.fail",
                    candidate_video_id=str(candidate_id),
                    error=str(exc),
                )
        await session.commit()
