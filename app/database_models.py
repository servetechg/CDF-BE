"""ORM models — the system of record. See Docs/Context/02-backend.md §12.

Cleaned up in Docs/Plans/07 to be pgAdmin-legible: self-explanatory table +
column names, confidence/opportunity scores folded onto the candidate row
(so one row shows the video AND what it scored — no 3-way join), and the
not-yet-used scaffolding tables (accounts, outreach, deep-media fingerprints)
dropped until the phases that need them arrive.

Seven tables, in pipeline order:
    youtube_videos    → the source video being protected
    analysis_runs     → one row per run (the tracking id everything links to)
    searches          → one row per individual query executed within a run
    search_results    → every result a search returned, verbatim (audit trail)
    candidate_videos  → each possible repost + its verdict AND scores
    downloaded_videos → the actual video file we pulled + where it's stored
    match_signals     → each individual comparison behind a candidate's score

`web/lib/types.ts` mirrors `models.py` (the Pydantic DTOs), not this file.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )


class YoutubeVideo(Base):
    """The source YouTube video an analysis run is trying to find reposts of."""

    __tablename__ = "youtube_videos"
    __table_args__ = (UniqueConstraint("platform_video_id"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    platform_video_id: Mapped[str] = mapped_column(Text, nullable=False)  # YouTube's own id
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)

    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    channel_id: Mapped[str | None] = mapped_column(Text)
    channel_title: Mapped[str | None] = mapped_column(Text)
    channel_handle: Mapped[str | None] = mapped_column(Text)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    published_at: Mapped[datetime | None]

    tags: Mapped[dict | None] = mapped_column(JSONB)
    stats: Mapped[dict | None] = mapped_column(JSONB)  # view/like/comment counts
    thumbnails: Mapped[dict | None] = mapped_column(JSONB)

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AnalysisRun(Base):
    """One row per analysis run — the tracking id every other row links back
    to. Logging binds `run_id = run:<id.hex[:12]>` to the same value."""

    __tablename__ = "analysis_runs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    youtube_video_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("youtube_videos.id", ondelete="CASCADE")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, default="running")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[dict | None] = mapped_column(JSONB)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (Index("ix_analysis_runs_status", "status"),)


class Search(Base):
    """One row per individual search query actually executed (e.g. one of the
    ~5 TikTok dorks built from the source video), with the nine-state outcome
    (§5.5) — critically distinguishing 'found nothing' (empty) from 'the
    search broke' (failed). Was previously one row per platform per run,
    which threw away which exact query text was used and how many hits THAT
    query specifically returned — see Docs/Plans/07's search-tracking
    follow-up."""

    __tablename__ = "searches"

    id: Mapped[uuid.UUID] = _uuid_pk()
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE")
    )
    platform: Mapped[str] = mapped_column(Text, nullable=False)  # tiktok|instagram|facebook
    provider: Mapped[str] = mapped_column(Text, nullable=False)  # searxng|serper|brave
    query: Mapped[str] = mapped_column(Text, nullable=False)  # the exact query text sent
    query_rank: Mapped[int | None] = mapped_column(Integer)  # 1 = most precise, from query_builder
    query_source: Mapped[str | None] = mapped_column(Text)  # title+channel|handle_guess|...
    state: Mapped[str] = mapped_column(Text, nullable=False, default="running")
    result_count: Mapped[int | None] = mapped_column(Integer)  # how many hits THIS query returned
    error: Mapped[dict | None] = mapped_column(JSONB)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    __table_args__ = (Index("ix_searches_run", "analysis_run_id"),)


class SearchResult(Base):
    """Every result a search returned, recorded verbatim — the paper trail,
    including results filtered out before becoming candidates.
    `canonical_url` is computed the same way `discovery/dedupe.py` normalizes
    candidate URLs, so it's a direct, exact join key against
    `candidate_videos.video_url` — the answer to "how many videos did THIS
    search actually lead to" is just a join, not a fuzzy string match."""

    __tablename__ = "search_results"

    id: Mapped[uuid.UUID] = _uuid_pk()
    search_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("searches.id", ondelete="CASCADE")
    )
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    result_url: Mapped[str | None] = mapped_column(Text)  # exactly as the engine returned it
    # normalized (matches dedupe.canonicalize_url) — joins directly to candidate_videos.video_url
    canonical_url: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (Index("ix_search_results_canonical_url", "canonical_url"),)


class CandidateVideo(Base):
    """A possible repost found on a platform, its verdict, AND its scores —
    confidence/opportunity are folded in here (not separate tables) so one
    row tells the whole story. The per-signal breakdown lives in
    `match_signals`, joinable by `candidate_video_id`."""

    __tablename__ = "candidate_videos"
    __table_args__ = (
        Index("ix_candidate_videos_run", "analysis_run_id"),
        Index("ix_candidate_videos_state", "analysis_run_id", "pipeline_state"),
        Index("ix_candidate_videos_confidence", "analysis_run_id", "confidence"),
        # Idempotent re-processing of the same (run, url) across retries.
        UniqueConstraint("analysis_run_id", "video_url", name="uq_candidate_run_url"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE")
    )
    youtube_video_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("youtube_videos.id")
    )
    platform: Mapped[str] = mapped_column(Text, nullable=False)  # tiktok|instagram|facebook
    video_url: Mapped[str | None] = mapped_column(Text)
    handle: Mapped[str | None] = mapped_column(Text)

    hydration_source: Mapped[str | None] = mapped_column(Text)  # ytdlp|oembed|html_fetch|none
    hydration_thin: Mapped[bool] = mapped_column(default=False)  # True = we got almost nothing
    hydrated_metadata: Mapped[dict | None] = mapped_column(JSONB)

    # --- Extracted video details (Docs/Plans/09). The full RawObservation
    # stays in hydrated_metadata above; these are the fields worth sorting and
    # filtering on directly in SQL/pgAdmin.
    title: Mapped[str | None] = mapped_column(Text)
    caption: Mapped[str | None] = mapped_column(Text)
    author_name: Mapped[str | None] = mapped_column(Text)  # display name, not @handle
    sound_name: Mapped[str | None] = mapped_column(Text)  # the TikTok track
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    published_at: Mapped[datetime | None]
    thumbnail_url: Mapped[str | None] = mapped_column(Text)
    view_count: Mapped[int | None] = mapped_column(BigInteger)
    like_count: Mapped[int | None] = mapped_column(BigInteger)
    comment_count: Mapped[int | None] = mapped_column(BigInteger)
    share_count: Mapped[int | None] = mapped_column(BigInteger)

    # --- Resumability (Docs/Plans/09). Which stage this candidate has
    # reached: discovered -> hydrated -> downloaded -> scored, plus the
    # *_failed terminals. A resumed run reads THIS, not an in-memory list.
    pipeline_state: Mapped[str] = mapped_column(
        Text, nullable=False, default="discovered", server_default="discovered"
    )
    error: Mapped[dict | None] = mapped_column(JSONB)
    discovered_rank: Mapped[int | None] = mapped_column(Integer)  # SERP order across the run
    search_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("searches.id", ondelete="SET NULL")
    )  # which query found it first

    # The verdict + the numbers behind it, all on one row.
    classification: Mapped[str] = mapped_column(Text, nullable=False, default="unknown")
    classification_reason: Mapped[dict | None] = mapped_column(JSONB)
    confidence: Mapped[int | None] = mapped_column(Integer)  # "is it the same video?" 0-100
    confidence_factors: Mapped[list | None] = mapped_column(JSONB)  # per-signal breakdown
    opportunity: Mapped[int | None] = mapped_column(Integer)  # "worth acting on?" 0-100
    opportunity_factors: Mapped[list | None] = mapped_column(JSONB)
    score_version: Mapped[str | None] = mapped_column(Text)  # scoring formula version

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class DownloadedVideo(Base):
    """The actual video file we pulled to object storage. `content_sha256` is
    the content key — identical videos found via different URLs share it."""

    __tablename__ = "downloaded_videos"
    __table_args__ = (
        Index("ix_downloaded_videos_sha256", "content_sha256"),
        # A resumed run re-running `_stage_download` for an already-downloaded
        # candidate must not create a second row for the same content
        # (Docs/Plans/09) — this was previously a bare INSERT with no dedupe.
        UniqueConstraint(
            "candidate_video_id", "content_sha256", name="uq_downloaded_candidate_sha256"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    candidate_video_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_videos.id", ondelete="CASCADE")
    )
    youtube_video_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("youtube_videos.id", ondelete="CASCADE")
    )
    storage_key: Mapped[str | None] = mapped_column(Text)  # MinIO/S3 object key
    content_sha256: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)  # what it was downloaded from
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="succeeded")
    retain_until: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MatchSignal(Base):
    """One comparison behind a candidate's confidence — e.g. title similarity,
    handle match, thumbnail distance. The 'show your work' table: one row per
    signal, with the raw value and the normalized 0-1 strength that fed the
    weighted confidence score."""

    __tablename__ = "match_signals"

    id: Mapped[uuid.UUID] = _uuid_pk()
    candidate_video_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidate_videos.id", ondelete="CASCADE")
    )
    signal: Mapped[str] = mapped_column(Text, nullable=False)  # see enums.EvidenceKind
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)  # raw value(s), e.g. {"raw": 0.9}
    strength: Mapped[float | None] = mapped_column(Numeric)  # normalized 0-1
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (Index("ix_match_signals_candidate", "candidate_video_id"),)
