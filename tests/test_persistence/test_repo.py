"""Persistence round-trip against a REAL Postgres (the docker-compose one this
project already requires — DATABASE_URL from settings/.env). Docs/Plans/07-
db-persistence-and-scoring.md. Every test runs inside one outer transaction
that's rolled back at teardown, so nothing here leaves data behind.

Deselected by default (`-m 'not integration'`) — run with `-m integration`.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest
from app import database_models as m
from app.db import engine
from app.persistence import repo
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(bind=conn, expire_on_commit=False)
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()


_INFO = {
    "id": "dQw4w9WgXcQ",
    "title": "Never Gonna Give You Up",
    "description": "the official video",
    "uploader": "Rick Astley",
    "uploader_id": "@RickAstleyYT",
    "duration": 213,
    "timestamp": 1700000000,
    "view_count": 1_000_000,
    "like_count": 50_000,
    "comment_count": 1_000,
    "tags": ["80s", "music"],
    "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
}


async def test_upsert_youtube_video_is_idempotent(db_session: AsyncSession) -> None:
    first = await repo.upsert_youtube_video(
        db_session,
        platform_video_id="test-idempotent-1",
        canonical_url="https://youtube.com/watch?v=test-idempotent-1",
        info=_INFO,
    )
    second = await repo.upsert_youtube_video(
        db_session,
        platform_video_id="test-idempotent-1",
        canonical_url="https://youtube.com/watch?v=test-idempotent-1",
        info={**_INFO, "title": "Updated Title"},
    )
    assert first.id == second.id
    assert second.title == "Updated Title"


async def test_bulk_insert_candidates_dedupes_on_run_and_url(db_session: AsyncSession) -> None:
    video = await repo.upsert_youtube_video(
        db_session,
        platform_video_id="test-cand-dedupe",
        canonical_url="https://youtube.com/watch?v=test-cand-dedupe",
        info=_INFO,
    )
    run = await repo.create_analysis_run(db_session, youtube_video_id=video.id)

    url = "https://www.tiktok.com/@rickastleyofficial/video/123"
    first_count = await repo.bulk_insert_candidates(
        db_session, run_id=run.id, youtube_video_id=video.id, platform="tiktok",
        rows=[{"video_url": url, "discovered_rank": 1, "search_id": None}],
    )
    # Re-offering the same (run, url) — the resume path re-running discovery —
    # must be a no-op, not a duplicate-key crash.
    second_count = await repo.bulk_insert_candidates(
        db_session, run_id=run.id, youtube_video_id=video.id, platform="tiktok",
        rows=[{"video_url": url, "discovered_rank": 1, "search_id": None}],
    )
    assert first_count == 1
    assert second_count == 0

    rows = (
        await db_session.execute(
            select(m.CandidateVideo).where(m.CandidateVideo.analysis_run_id == run.id)
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].pipeline_state == "discovered"


async def test_set_candidate_hydration_updates_details_and_state(
    db_session: AsyncSession,
) -> None:
    video = await repo.upsert_youtube_video(
        db_session,
        platform_video_id="test-cand-hydrate",
        canonical_url="https://youtube.com/watch?v=test-cand-hydrate",
        info=_INFO,
    )
    run = await repo.create_analysis_run(db_session, youtube_video_id=video.id)
    url = "https://www.tiktok.com/@rickastleyofficial/video/456"
    await repo.bulk_insert_candidates(
        db_session, run_id=run.id, youtube_video_id=video.id, platform="tiktok",
        rows=[{"video_url": url, "discovered_rank": 1, "search_id": None}],
    )
    [candidate] = await repo.candidates_in_state(db_session, run.id, "discovered")

    await repo.set_candidate_hydration(
        db_session, candidate.id,
        handle="rickastleyofficial", hydration_source="ytdlp", hydration_thin=False,
        hydrated_metadata={"platform": "tiktok", "url": url},
        details={"title": "t", "caption": "c", "view_count": 100},
        state="hydrated",
    )
    refreshed = await db_session.get(m.CandidateVideo, candidate.id)
    assert refreshed is not None
    assert refreshed.pipeline_state == "hydrated"
    assert refreshed.handle == "rickastleyofficial"
    assert refreshed.title == "t"
    assert refreshed.view_count == 100

    still_discovered = await repo.candidates_in_state(db_session, run.id, "discovered")
    assert still_discovered == []
    now_hydrated = await repo.candidates_in_state(db_session, run.id, "hydrated")
    assert [c.id for c in now_hydrated] == [candidate.id]


async def test_full_write_chain_persists_every_row(db_session: AsyncSession) -> None:
    video = await repo.upsert_youtube_video(
        db_session,
        platform_video_id="test-full-chain",
        canonical_url="https://youtube.com/watch?v=test-full-chain",
        info=_INFO,
    )
    run = await repo.create_analysis_run(db_session, youtube_video_id=video.id)
    assert run.status == "running"

    search = await repo.create_search(
        db_session, run_id=run.id, platform="tiktok", provider="searxng",
        query='(site:tiktok.com) "rick astley" official',
        query_rank=1, query_source="title+channel",
    )
    await repo.add_search_result(
        db_session, search_id=search.id, platform="tiktok",
        result_url="https://www.tiktok.com/@u/video/1",
        canonical_url="https://www.tiktok.com/@u/video/1",
        payload={"source": "searxng"},
    )
    await repo.set_search_state(db_session, search.id, "succeeded", result_count=1)

    await repo.bulk_insert_candidates(
        db_session, run_id=run.id, youtube_video_id=video.id, platform="tiktok",
        rows=[
            {
                "video_url": "https://www.tiktok.com/@u/video/1",
                "discovered_rank": 1,
                "search_id": search.id,
            }
        ],
    )
    [candidate] = await repo.candidates_in_state(db_session, run.id, "discovered")
    await repo.set_candidate_hydration(
        db_session, candidate.id,
        handle="u", hydration_source="ytdlp", hydration_thin=False,
        hydrated_metadata={"platform": "tiktok", "url": "https://www.tiktok.com/@u/video/1"},
        details={"title": "t"}, state="hydrated",
    )

    downloaded = await repo.create_downloaded_video(
        db_session, candidate_video_id=candidate.id,
        storage_key="candidates/test/1-abcd1234.mp4",
        content_sha256="a" * 64, size_bytes=1024, source_url="https://www.tiktok.com/@u/video/1",
    )
    assert downloaded is not None
    assert downloaded.storage_key == "candidates/test/1-abcd1234.mp4"

    await repo.add_match_signal(
        db_session, candidate_video_id=candidate.id, signal="title_cos",
        value={"raw": 0.9}, strength=0.9,
    )

    # The folded score write — verdict + confidence + opportunity in one call.
    await repo.set_scores(
        db_session, candidate.id,
        classification="repost", classification_reason={"signals": ["title_cos"]},
        confidence=85, confidence_factors=[["title_cos", 0.9, 0.08]],
        opportunity=60, opportunity_factors=[{"name": "distribution_gap", "value": True}],
        score_version="v2.0",
    )
    await repo.set_run_status(db_session, run.id, "succeeded")

    await db_session.flush()

    refreshed_run = await db_session.get(m.AnalysisRun, run.id)
    assert refreshed_run is not None
    assert refreshed_run.status == "succeeded"

    refreshed_candidate = await db_session.get(m.CandidateVideo, candidate.id)
    assert refreshed_candidate is not None
    # everything folded onto the one candidate row:
    assert refreshed_candidate.classification == "repost"
    assert refreshed_candidate.confidence == 85
    assert refreshed_candidate.opportunity == 60
    assert refreshed_candidate.score_version == "v2.0"

    signal_rows = (
        await db_session.execute(
            select(m.MatchSignal).where(m.MatchSignal.candidate_video_id == candidate.id)
        )
    ).scalars().all()
    assert len(signal_rows) == 1
    assert signal_rows[0].signal == "title_cos"

    downloaded_rows = (
        await db_session.execute(
            select(m.DownloadedVideo).where(
                m.DownloadedVideo.candidate_video_id == candidate.id
            )
        )
    ).scalars().all()
    assert len(downloaded_rows) == 1
    assert downloaded_rows[0].content_sha256 == "a" * 64

    # the search itself is durably queryable: exact query text + rank/source.
    # refresh() forces a re-read — set_search_state's bulk UPDATE doesn't
    # update the already-loaded `search` object's in-memory attributes.
    await db_session.refresh(search)
    refreshed_search = search
    assert refreshed_search.query == '(site:tiktok.com) "rick astley" official'
    assert refreshed_search.query_rank == 1
    assert refreshed_search.query_source == "title+channel"
    assert refreshed_search.state == "succeeded"
    assert refreshed_search.result_count == 1

    # a search_result's canonical_url is a direct join key to candidate_videos —
    # this is what makes "how many videos did this search lead to" a plain join.
    yielded = (
        await db_session.execute(
            select(m.SearchResult, m.CandidateVideo)
            .join(m.CandidateVideo, m.CandidateVideo.video_url == m.SearchResult.canonical_url)
            .where(m.SearchResult.search_id == search.id)
        )
    ).all()
    assert len(yielded) == 1
    assert yielded[0][1].id == candidate.id
