"""Orchestrator stage behaviour against a REAL Postgres (Docs/Plans/09) — the
same fixture pattern as `tests/test_persistence/test_repo.py`: one outer
transaction per test, rolled back at teardown, nothing left behind.

Deselected by default (`-m 'not integration'`) — run with `-m integration`.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest
from app import database_models as m
from app.db import engine
from app.discovery.source_signals import SourceSignals
from app.enums import PipelineState
from app.persistence import repo
from app.pipeline import orchestrator
from app.pipeline.orchestrator import RunContext, _stage_discover, _stage_hydrate
from app.platforms.base import RawObservation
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


async def _make_run(session: AsyncSession, *, platform_video_id: str) -> RunContext:
    video = await repo.upsert_youtube_video(
        session, platform_video_id=platform_video_id,
        canonical_url=f"https://youtube.com/watch?v={platform_video_id}",
        info={"title": "t", "uploader": "Channel Name"},
    )
    run = await repo.create_analysis_run(session, youtube_video_id=video.id)
    return RunContext(
        run=run, video=video, info={"title": "t"},
        signals=SourceSignals(handle_guesses=["channelname"]),
        source_thumb_hash=None,
    )


async def _seed_search_results(session: AsyncSession, ctx: RunContext, urls: list[str]) -> None:
    search = await repo.create_search(
        session, run_id=ctx.run.id, platform="tiktok", provider="searxng",
        query="q", query_rank=1, query_source="test",
    )
    for url in urls:
        await repo.add_search_result(
            session, search_id=search.id, platform="tiktok", result_url=url,
            canonical_url=url, payload={},
        )
    await repo.set_search_state(session, search.id, "succeeded", result_count=len(urls))
    await session.flush()


async def test_stage_discover_filters_dedupes_and_ranks(db_session: AsyncSession) -> None:
    ctx = await _make_run(db_session, platform_video_id="discover-1")
    await _seed_search_results(
        db_session, ctx,
        [
            "https://www.tiktok.com/@a/video/111",
            "https://www.tiktok.com/@a/video/111",  # duplicate
            "https://www.tiktok.com/@b/video/222",
            "https://www.tiktok.com/not-a-video-page",  # doesn't match the pattern
            "https://www.instagram.com/reel/xyz",  # wrong platform
        ],
    )

    await _stage_discover(db_session, ctx)

    rows = (
        await db_session.execute(
            select(m.CandidateVideo)
            .where(m.CandidateVideo.analysis_run_id == ctx.run.id)
            .order_by(m.CandidateVideo.discovered_rank)
        )
    ).scalars().all()
    assert [r.video_url for r in rows] == [
        "https://www.tiktok.com/@a/video/111",
        "https://www.tiktok.com/@b/video/222",
    ]
    assert [r.discovered_rank for r in rows] == [1, 2]
    assert all(r.pipeline_state == "discovered" for r in rows)


async def test_stage_discover_respects_candidate_cap(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(orchestrator.settings, "candidate_download_max", 2)
    ctx = await _make_run(db_session, platform_video_id="discover-cap")
    await _seed_search_results(
        db_session, ctx,
        [f"https://www.tiktok.com/@a/video/{i}" for i in range(5)],
    )

    await _stage_discover(db_session, ctx)

    rows = (
        await db_session.execute(
            select(m.CandidateVideo).where(m.CandidateVideo.analysis_run_id == ctx.run.id)
        )
    ).scalars().all()
    assert len(rows) == 2


async def test_stage_discover_rerun_is_a_noop(db_session: AsyncSession) -> None:
    """The resume path re-runs `_stage_discover` against already-processed
    search_results — must not duplicate candidate rows (ON CONFLICT DO
    NOTHING against uq_candidate_run_url)."""
    ctx = await _make_run(db_session, platform_video_id="discover-rerun")
    await _seed_search_results(
        db_session, ctx, ["https://www.tiktok.com/@a/video/999"]
    )

    await _stage_discover(db_session, ctx)
    await _stage_discover(db_session, ctx)

    rows = (
        await db_session.execute(
            select(m.CandidateVideo).where(m.CandidateVideo.analysis_run_id == ctx.run.id)
        )
    ).scalars().all()
    assert len(rows) == 1


async def test_stage_hydrate_isolates_a_failing_candidate(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One candidate's hydrator raising must not stop its batch-mate from
    being hydrated and persisted (Docs/Plans/09 — `run_batched` isolates
    per-item failures; the SAVEPOINT in `on_batch` isolates persistence
    failures the same way Plan 07's per-candidate loop did)."""
    ctx = await _make_run(db_session, platform_video_id="hydrate-isolate")
    good_url = "https://www.tiktok.com/@a/video/1"
    bad_url = "https://www.tiktok.com/@b/video/2"
    await repo.bulk_insert_candidates(
        db_session, run_id=ctx.run.id, youtube_video_id=ctx.video.id, platform="tiktok",
        rows=[
            {"video_url": good_url, "discovered_rank": 1, "search_id": None},
            {"video_url": bad_url, "discovered_rank": 2, "search_id": None},
        ],
    )

    async def fake_hydrate(url: str) -> RawObservation:
        if url == bad_url:
            raise RuntimeError("hydration blew up")
        return RawObservation(
            platform="tiktok", url=url, title="t", caption="c", handle="a",
            thumbnail_url=None, duration_seconds=10, published_at=None,
            payload={"hydration_source": "ytdlp", "view_count": 5},
        )

    monkeypatch.setitem(orchestrator._HYDRATORS, "tiktok", fake_hydrate)

    await _stage_hydrate(db_session, ctx)

    good = (
        await db_session.execute(
            select(m.CandidateVideo).where(m.CandidateVideo.video_url == good_url)
        )
    ).scalar_one()
    bad = (
        await db_session.execute(
            select(m.CandidateVideo).where(m.CandidateVideo.video_url == bad_url)
        )
    ).scalar_one()
    assert good.pipeline_state == PipelineState.HYDRATED.value
    assert good.title == "t"
    assert good.view_count == 5
    assert bad.pipeline_state == PipelineState.HYDRATE_FAILED.value
    assert bad.error is not None


async def test_stage_hydrate_rerun_only_processes_still_discovered(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The resume primitive: a candidate already advanced past `discovered`
    is not re-hydrated on a second call."""
    ctx = await _make_run(db_session, platform_video_id="hydrate-resume")
    url = "https://www.tiktok.com/@a/video/1"
    await repo.bulk_insert_candidates(
        db_session, run_id=ctx.run.id, youtube_video_id=ctx.video.id, platform="tiktok",
        rows=[{"video_url": url, "discovered_rank": 1, "search_id": None}],
    )

    calls = 0

    async def fake_hydrate(u: str) -> RawObservation:
        nonlocal calls
        calls += 1
        return RawObservation(
            platform="tiktok", url=u, title="t", caption="c", handle="a",
            thumbnail_url=None, duration_seconds=10, published_at=None,
            payload={"hydration_source": "ytdlp"},
        )

    monkeypatch.setitem(orchestrator._HYDRATORS, "tiktok", fake_hydrate)

    await _stage_hydrate(db_session, ctx)
    await _stage_hydrate(db_session, ctx)  # simulates a resumed run re-entering this stage

    assert calls == 1
