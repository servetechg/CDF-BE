"""ORM models — the system of record. Mirrors the DDL in §12 of the design doc.

`web/lib/types.ts` mirrors `models.py` (the Pydantic DTOs), not this file
directly — these are storage shapes, not API shapes.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )


class SourceVideo(Base):
    __tablename__ = "source_videos"
    __table_args__ = (UniqueConstraint("platform", "platform_video_id"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    platform: Mapped[str] = mapped_column(Text, nullable=False, default="youtube")
    platform_video_id: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)

    title: Mapped[str | None] = mapped_column(Text)
    channel_id: Mapped[str | None] = mapped_column(Text)
    channel_title: Mapped[str | None] = mapped_column(Text)
    channel_handle: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None]
    duration_seconds: Mapped[int | None] = mapped_column(Integer)

    tags: Mapped[dict | None] = mapped_column(JSONB)
    category_id: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[dict | None] = mapped_column(JSONB)
    thumbnails: Mapped[dict | None] = mapped_column(JSONB)
    thumbnail_hashes: Mapped[dict | None] = mapped_column(JSONB)

    transcript: Mapped[dict | None] = mapped_column(JSONB)
    transcript_source: Mapped[str | None] = mapped_column(Text)  # yt_captions|ytdlp|whisper|none

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AnalysisJob(Base):
    __tablename__ = "analysis_jobs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    source_video_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("source_videos.id", ondelete="CASCADE")
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[dict | None] = mapped_column(JSONB)
    enqueued_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (Index("ix_jobs_status", "status"),)


class ProviderRun(Base):
    __tablename__ = "provider_runs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    analysis_job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_jobs.id", ondelete="CASCADE")
    )
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    # serper|brave|searxng|oembed|html|ytdlp|manual|youtube
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, default="pending")  # §5.5, nine states
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_units: Mapped[float | None] = mapped_column(Numeric)
    error: Mapped[dict | None] = mapped_column(JSONB)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    __table_args__ = (Index("ix_provider_runs_job", "analysis_job_id"),)


class RawObservation(Base):
    """The audit trail: exactly what a provider returned, verbatim."""

    __tablename__ = "raw_observations"

    id: Mapped[uuid.UUID] = _uuid_pk()
    provider_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("provider_runs.id", ondelete="CASCADE")
    )
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    observed_url: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Candidate(Base):
    __tablename__ = "candidates"

    id: Mapped[uuid.UUID] = _uuid_pk()
    analysis_job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_jobs.id", ondelete="CASCADE")
    )
    source_video_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("source_videos.id")
    )
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    candidate_url: Mapped[str | None] = mapped_column(Text)
    handle: Mapped[str | None] = mapped_column(Text)

    hydration_source: Mapped[str | None] = mapped_column(Text)  # oembed|html|ytdlp|manual|none
    evidence_hints: Mapped[str | None] = mapped_column(Text)  # 'thin' when hydration failed
    hydrated_metadata: Mapped[dict | None] = mapped_column(JSONB)

    classification: Mapped[str] = mapped_column(Text, nullable=False, default="unknown")
    classification_reason: Mapped[dict | None] = mapped_column(JSONB)
    review_status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    source: Mapped[str] = mapped_column(Text, nullable=False, default="auto")  # auto|manual

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (Index("ix_candidates_job", "analysis_job_id"),)


class EvidenceItem(Base):
    """One row per comparison actually performed."""

    __tablename__ = "evidence_items"

    id: Mapped[uuid.UUID] = _uuid_pk()
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)  # see enums.EvidenceKind
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)  # hamming, cosine, span, ...
    strength: Mapped[float | None] = mapped_column(Numeric)
    provider_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("provider_runs.id")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (Index("ix_evidence_candidate", "candidate_id"),)


class MatchScore(Base):
    __tablename__ = "match_scores"

    id: Mapped[uuid.UUID] = _uuid_pk()
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id", ondelete="CASCADE")
    )
    value: Mapped[int] = mapped_column(Integer, nullable=False)
    factors: Mapped[list] = mapped_column(JSONB, nullable=False)
    score_version: Mapped[str] = mapped_column(Text, nullable=False)  # never mutated
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class OpportunityScore(Base):
    """Same shape as MatchScore, DIFFERENT factors. Never merged with it."""

    __tablename__ = "opportunity_scores"

    id: Mapped[uuid.UUID] = _uuid_pk()
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id", ondelete="CASCADE")
    )
    value: Mapped[int] = mapped_column(Integer, nullable=False)
    factors: Mapped[list] = mapped_column(JSONB, nullable=False)
    score_version: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (UniqueConstraint("project_id", "candidate_id"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE")
    )
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, default="new")
    notes: Mapped[str | None] = mapped_column(Text)
    snapshot: Mapped[dict | None] = mapped_column(JSONB)  # scores frozen at save time
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class OutreachDraft(Base):
    __tablename__ = "outreach_drafts"

    id: Mapped[uuid.UUID] = _uuid_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE")
    )
    tone: Mapped[str | None] = mapped_column(Text)
    classification: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_refs: Mapped[dict | None] = mapped_column(JSONB)
    engine: Mapped[str] = mapped_column(Text, nullable=False, default="template")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MediaAsset(Base):
    __tablename__ = "media_assets"

    id: Mapped[uuid.UUID] = _uuid_pk()
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id")
    )
    source_video_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("source_videos.id")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, default="awaiting_upload")
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    # NOT NULL: no processing without consent
    consent: Mapped[dict] = mapped_column(JSONB, nullable=False)

    ffprobe: Mapped[dict | None] = mapped_column(JSONB)
    videohash: Mapped[str | None] = mapped_column(Text)
    phash_seq: Mapped[dict | None] = mapped_column(JSONB)
    vpdq: Mapped[bytes | None]
    tmk: Mapped[bytes | None]
    ocr_spans: Mapped[dict | None] = mapped_column(JSONB)
    transcript: Mapped[dict | None] = mapped_column(JSONB)

    retain_until: Mapped[datetime | None]  # default now() + MEDIA_RETENTION_DAYS
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AudioFingerprint(Base):
    """The local Chromaprint index. See §8 — no AcoustID, no network call."""

    __tablename__ = "audio_fingerprints"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_video_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("source_videos.id", ondelete="CASCADE")
    )
    media_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media_assets.id", ondelete="CASCADE")
    )
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False)  # gate by length FIRST
    fpcalc_version: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint_raw: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False)
    fingerprint_b64: Mapped[str] = mapped_column(Text, nullable=False)
    fp_simhash: Mapped[int | None] = mapped_column(BigInteger)  # 64-bit locality key
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        Index("idx_audio_fp_duration", "duration_seconds"),
        Index("idx_audio_fp_simhash", "fp_simhash"),
        Index("idx_audio_fp_source", "source_video_id"),
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    hashed_api_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = _uuid_pk()
    owner_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
