"""The persistence layer. See Docs/Plans/07-db-persistence-and-scoring.md.

Every write to Postgres in this service goes through one of these functions —
nothing else opens a session for writes. Each is idempotent: upserts use
PostgreSQL's `ON CONFLICT` against a real unique constraint wherever one
exists, so re-running a run (a crash-retry, a duplicate enqueue) never
duplicates rows.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import database_models as m
from app.infra.logging import get_logger

log = get_logger(__name__)


async def upsert_youtube_video(
    session: AsyncSession,
    *,
    platform_video_id: str,
    canonical_url: str,
    info: dict[str, Any],
) -> m.YoutubeVideo:
    """Keyed on `platform_video_id` — the same source video re-analyzed in a
    later run reuses this row instead of duplicating it."""
    published_at = None
    if info.get("timestamp"):
        published_at = datetime.fromtimestamp(int(info["timestamp"]), tz=UTC)
    stmt = (
        insert(m.YoutubeVideo)
        .values(
            platform_video_id=platform_video_id,
            canonical_url=canonical_url,
            title=info.get("title"),
            description=info.get("description"),
            channel_id=info.get("channel_id"),
            channel_title=info.get("uploader"),
            channel_handle=info.get("uploader_id"),
            duration_seconds=info.get("duration"),
            published_at=published_at,
            tags={"tags": info.get("tags")},
            stats={
                "view_count": info.get("view_count"),
                "like_count": info.get("like_count"),
                "comment_count": info.get("comment_count"),
            },
            thumbnails={"thumbnail": info.get("thumbnail")},
        )
        .on_conflict_do_update(
            index_elements=[m.YoutubeVideo.platform_video_id],
            set_={
                "title": info.get("title"),
                "description": info.get("description"),
                "duration_seconds": info.get("duration"),
                "published_at": published_at,
            },
        )
        .returning(m.YoutubeVideo)
        # Without this, a second upsert within the same session/identity-map
        # returns the FIRST call's cached in-memory object unchanged instead
        # of reflecting the just-executed UPDATE — a real bug caught by
        # tests/test_persistence/test_repo.py, not a hypothetical.
        .execution_options(populate_existing=True)
    )
    row = (await session.execute(stmt)).scalar_one()
    log.info("db.youtube_video.upsert", id=str(row.id), platform_video_id=platform_video_id)
    return row


async def create_analysis_run(
    session: AsyncSession, *, youtube_video_id: uuid.UUID
) -> m.AnalysisRun:
    run = m.AnalysisRun(
        youtube_video_id=youtube_video_id, status="running", started_at=datetime.now(UTC)
    )
    session.add(run)
    await session.flush()
    log.info("db.run.create", run_id=str(run.id))
    return run


async def set_run_status(
    session: AsyncSession,
    run_id: uuid.UUID,
    status: str,
    error: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        update(m.AnalysisRun)
        .where(m.AnalysisRun.id == run_id)
        .values(status=status, error=error, finished_at=datetime.now(UTC))
    )
    log.info("db.run.status", run_id=str(run_id), status=status)


async def create_search(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    platform: str,
    provider: str,
    query: str,
    query_rank: int | None = None,
    query_source: str | None = None,
) -> m.Search:
    """One row per individual query actually executed — `query` is the exact
    text sent to the search backend, so a later "how much did this search
    find" question is answerable without re-deriving it from logs."""
    search = m.Search(
        analysis_run_id=run_id,
        platform=platform,
        provider=provider,
        query=query,
        query_rank=query_rank,
        query_source=query_source,
        state="running",
        started_at=datetime.now(UTC),
    )
    session.add(search)
    await session.flush()
    return search


async def set_search_state(
    session: AsyncSession,
    search_id: uuid.UUID,
    state: str,
    *,
    result_count: int | None = None,
    error: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        update(m.Search)
        .where(m.Search.id == search_id)
        .values(state=state, result_count=result_count, error=error, finished_at=datetime.now(UTC))
    )


async def add_search_result(
    session: AsyncSession,
    *,
    search_id: uuid.UUID,
    platform: str,
    result_url: str | None,
    canonical_url: str | None,
    payload: dict[str, Any],
) -> None:
    session.add(
        m.SearchResult(
            search_id=search_id, platform=platform, result_url=result_url,
            canonical_url=canonical_url, payload=payload,
        )
    )


async def bulk_insert_candidates(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    youtube_video_id: uuid.UUID | None,
    platform: str,
    rows: list[dict[str, Any]],
) -> int:
    """One INSERT for the whole discovered set (Docs/Plans/09) — up to ~500
    rows in one round trip instead of 500. `ON CONFLICT DO NOTHING` against
    `uq_candidate_run_url` makes a re-run/resume of `_stage_discover` a no-op
    instead of a duplicate-key crash.

    `rows` items: `{"video_url": str, "discovered_rank": int, "search_id": UUID|None}`.
    """
    if not rows:
        return 0
    stmt = (
        insert(m.CandidateVideo)
        .values(
            [
                {
                    "analysis_run_id": run_id,
                    "youtube_video_id": youtube_video_id,
                    "platform": platform,
                    "pipeline_state": "discovered",
                    **r,
                }
                for r in rows
            ]
        )
        .on_conflict_do_nothing(constraint="uq_candidate_run_url")
        .returning(m.CandidateVideo.id)
    )
    inserted = len((await session.execute(stmt)).scalars().all())
    log.info(
        "db.candidates.bulk_insert", run_id=str(run_id), offered=len(rows), inserted=inserted
    )
    return inserted


async def candidates_in_state(
    session: AsyncSession, run_id: uuid.UUID, *states: str, limit: int | None = None
) -> list[m.CandidateVideo]:
    """The resume primitive: every candidate in this run still owing the work
    represented by `states` (Docs/Plans/09) — read from Postgres, not an
    in-memory list, so a stage can be re-entered after a crash for free."""
    stmt = (
        select(m.CandidateVideo)
        .where(
            m.CandidateVideo.analysis_run_id == run_id,
            m.CandidateVideo.pipeline_state.in_(states),
        )
        .order_by(m.CandidateVideo.discovered_rank.asc().nulls_last())
    )
    if limit is not None:
        stmt = stmt.limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def set_candidate_hydration(
    session: AsyncSession,
    candidate_id: uuid.UUID,
    *,
    handle: str | None,
    hydration_source: str | None,
    hydration_thin: bool,
    hydrated_metadata: dict[str, Any],
    details: dict[str, Any],
    state: str,
) -> None:
    """One UPDATE writing the promoted detail columns (title/caption/author/
    sound/counts — see `_details_from_obs`), the full `hydrated_metadata`
    JSONB, and the new `pipeline_state` together, so a row is never
    half-updated (Docs/Plans/09)."""
    await session.execute(
        update(m.CandidateVideo)
        .where(m.CandidateVideo.id == candidate_id)
        .values(
            handle=handle,
            hydration_source=hydration_source,
            hydration_thin=hydration_thin,
            hydrated_metadata=hydrated_metadata,
            pipeline_state=state,
            error=None,
            **details,
        )
    )


async def set_candidate_state(
    session: AsyncSession,
    candidate_id: uuid.UUID,
    state: str,
    *,
    error: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        update(m.CandidateVideo)
        .where(m.CandidateVideo.id == candidate_id)
        .values(pipeline_state=state, error=error)
    )


async def run_summary(session: AsyncSession, run_id: uuid.UUID) -> dict[str, int]:
    """Counts for the final `analysis.done` log line and the CLI summary
    (Docs/Plans/09) — how many candidates landed in each pipeline stage and
    each classification, in one pair of GROUP BY queries."""
    total = (
        await session.execute(
            select(func.count()).select_from(m.CandidateVideo).where(
                m.CandidateVideo.analysis_run_id == run_id
            )
        )
    ).scalar_one()
    by_state = (
        await session.execute(
            select(m.CandidateVideo.pipeline_state, func.count())
            .where(m.CandidateVideo.analysis_run_id == run_id)
            .group_by(m.CandidateVideo.pipeline_state)
        )
    ).all()
    by_classification = (
        await session.execute(
            select(m.CandidateVideo.classification, func.count())
            .where(m.CandidateVideo.analysis_run_id == run_id)
            .group_by(m.CandidateVideo.classification)
        )
    ).all()
    summary: dict[str, int] = {"total": total}
    summary.update({f"state_{state}": count for state, count in by_state})
    summary.update({f"class_{cls}": count for cls, count in by_classification})
    return summary


async def create_downloaded_video(
    session: AsyncSession,
    *,
    candidate_video_id: uuid.UUID | None = None,
    youtube_video_id: uuid.UUID | None = None,
    storage_key: str,
    content_sha256: str,
    size_bytes: int,
    source_url: str,
    status: str = "succeeded",
    retain_until: datetime | None = None,
) -> m.DownloadedVideo | None:
    """`ON CONFLICT DO NOTHING` against `uq_downloaded_candidate_sha256` — a
    resumed run re-running `_stage_download` for an already-downloaded
    candidate must not create a second row for the same content
    (Docs/Plans/09). Returns `None` on a no-op conflict."""
    stmt = (
        insert(m.DownloadedVideo)
        .values(
            candidate_video_id=candidate_video_id,
            youtube_video_id=youtube_video_id,
            storage_key=storage_key,
            content_sha256=content_sha256,
            size_bytes=size_bytes,
            source_url=source_url,
            status=status,
            retain_until=retain_until,
        )
        .on_conflict_do_nothing(constraint="uq_downloaded_candidate_sha256")
        .returning(m.DownloadedVideo)
    )
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        log.info(
            "db.downloaded_video.duplicate",
            candidate_video_id=str(candidate_video_id) if candidate_video_id else None,
            sha256=content_sha256[:12],
        )
        return None
    log.info(
        "db.downloaded_video.create",
        id=str(row.id),
        sha256=content_sha256[:12],
        storage_key=storage_key,
    )
    return row


async def add_match_signal(
    session: AsyncSession,
    *,
    candidate_video_id: uuid.UUID,
    signal: str,
    value: dict[str, Any],
    strength: float | None,
) -> None:
    session.add(
        m.MatchSignal(
            candidate_video_id=candidate_video_id, signal=signal, value=value, strength=strength
        )
    )


async def set_scores(
    session: AsyncSession,
    candidate_video_id: uuid.UUID,
    *,
    classification: str,
    classification_reason: dict[str, Any] | None,
    confidence: int,
    confidence_factors: list[Any],
    opportunity: int,
    opportunity_factors: list[Any],
    score_version: str,
) -> None:
    """Folds the former match_scores + opportunity_scores + classification
    writes into one UPDATE on the candidate row — so the candidate_videos
    table alone shows the video AND everything it scored."""
    await session.execute(
        update(m.CandidateVideo)
        .where(m.CandidateVideo.id == candidate_video_id)
        .values(
            classification=classification,
            classification_reason=classification_reason,
            confidence=confidence,
            confidence_factors=confidence_factors,
            opportunity=opportunity,
            opportunity_factors=opportunity_factors,
            score_version=score_version,
        )
    )
