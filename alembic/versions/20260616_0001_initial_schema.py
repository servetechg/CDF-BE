"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-06-16

Mirrors §12 of Docs/02-backend.md and app/database_models.py exactly. This is
the Milestone 1B schema — every table the service needs, none of it populated
by real providers yet (those are still stubbed behind adapter interfaces).
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS pgcrypto')

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("email", sa.Text(), nullable=False, unique=True),
        sa.Column("hashed_api_key", sa.Text()),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "source_videos",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("platform", sa.Text(), nullable=False, server_default="youtube"),
        sa.Column("platform_video_id", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("title", sa.Text()),
        sa.Column("channel_id", sa.Text()),
        sa.Column("channel_title", sa.Text()),
        sa.Column("channel_handle", sa.Text()),
        sa.Column("description", sa.Text()),
        sa.Column("published_at", sa.TIMESTAMP(timezone=True)),
        sa.Column("duration_seconds", sa.Integer()),
        sa.Column("tags", postgresql.JSONB()),
        sa.Column("category_id", sa.Text()),
        sa.Column("stats", postgresql.JSONB()),
        sa.Column("thumbnails", postgresql.JSONB()),
        sa.Column("thumbnail_hashes", postgresql.JSONB()),
        sa.Column("transcript", postgresql.JSONB()),
        sa.Column("transcript_source", sa.Text()),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("platform", "platform_video_id"),
    )

    op.create_table(
        "analysis_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_video_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("source_videos.id", ondelete="CASCADE")),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id")),
        sa.Column("status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", postgresql.JSONB()),
        sa.Column("enqueued_at", sa.TIMESTAMP(timezone=True)),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True)),
        sa.Column("finished_at", sa.TIMESTAMP(timezone=True)),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_jobs_status", "analysis_jobs", ["status"])

    op.create_table(
        "provider_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("analysis_job_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analysis_jobs.id", ondelete="CASCADE")),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_units", sa.Numeric()),
        sa.Column("error", postgresql.JSONB()),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True)),
        sa.Column("finished_at", sa.TIMESTAMP(timezone=True)),
    )
    op.create_index("ix_provider_runs_job", "provider_runs", ["analysis_job_id"])

    op.create_table(
        "raw_observations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("provider_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("provider_runs.id", ondelete="CASCADE")),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("observed_url", sa.Text()),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("observed_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "candidates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("analysis_job_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analysis_jobs.id", ondelete="CASCADE")),
        sa.Column("source_video_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("source_videos.id")),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("candidate_url", sa.Text()),
        sa.Column("handle", sa.Text()),
        sa.Column("hydration_source", sa.Text()),
        sa.Column("evidence_hints", sa.Text()),
        sa.Column("hydrated_metadata", postgresql.JSONB()),
        sa.Column("classification", sa.Text(), nullable=False, server_default="unknown"),
        sa.Column("classification_reason", postgresql.JSONB()),
        sa.Column("review_status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("source", sa.Text(), nullable=False, server_default="auto"),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_candidates_job", "candidates", ["analysis_job_id"])

    op.create_table(
        "evidence_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("candidates.id", ondelete="CASCADE")),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("value", postgresql.JSONB(), nullable=False),
        sa.Column("strength", sa.Numeric()),
        sa.Column("provider_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("provider_runs.id")),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_evidence_candidate", "evidence_items", ["candidate_id"])

    op.create_table(
        "match_scores",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("candidates.id", ondelete="CASCADE")),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.Column("factors", postgresql.JSONB(), nullable=False),
        sa.Column("score_version", sa.Text(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "opportunity_scores",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("candidates.id", ondelete="CASCADE")),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.Column("factors", postgresql.JSONB(), nullable=False),
        sa.Column("score_version", sa.Text(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "leads",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE")),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("candidates.id")),
        sa.Column("status", sa.Text(), nullable=False, server_default="new"),
        sa.Column("notes", sa.Text()),
        sa.Column("snapshot", postgresql.JSONB()),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("project_id", "candidate_id"),
    )

    op.create_table(
        "outreach_drafts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leads.id", ondelete="CASCADE")),
        sa.Column("tone", sa.Text()),
        sa.Column("classification", sa.Text()),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("evidence_refs", postgresql.JSONB()),
        sa.Column("engine", sa.Text(), nullable=False, server_default="template"),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "media_assets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("candidates.id")),
        sa.Column("source_video_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("source_videos.id")),
        sa.Column("status", sa.Text(), nullable=False, server_default="awaiting_upload"),
        sa.Column("size_bytes", sa.BigInteger()),
        sa.Column("consent", postgresql.JSONB(), nullable=False),
        sa.Column("ffprobe", postgresql.JSONB()),
        sa.Column("videohash", sa.Text()),
        sa.Column("phash_seq", postgresql.JSONB()),
        sa.Column("vpdq", sa.LargeBinary()),
        sa.Column("tmk", sa.LargeBinary()),
        sa.Column("ocr_spans", postgresql.JSONB()),
        sa.Column("transcript", postgresql.JSONB()),
        sa.Column("retain_until", sa.TIMESTAMP(timezone=True)),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "audio_fingerprints",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("source_video_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("source_videos.id", ondelete="CASCADE")),
        sa.Column("media_asset_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("media_assets.id", ondelete="CASCADE")),
        sa.Column("duration_seconds", sa.Float(), nullable=False),
        sa.Column("fpcalc_version", sa.Text(), nullable=False),
        sa.Column("fingerprint_raw", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column("fingerprint_b64", sa.Text(), nullable=False),
        sa.Column("fp_simhash", sa.BigInteger()),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("idx_audio_fp_duration", "audio_fingerprints", ["duration_seconds"])
    op.create_index("idx_audio_fp_simhash", "audio_fingerprints", ["fp_simhash"])
    op.create_index("idx_audio_fp_source", "audio_fingerprints", ["source_video_id"])

    op.create_table(
        "audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB()),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("audit_events")
    op.drop_table("audio_fingerprints")
    op.drop_table("media_assets")
    op.drop_table("outreach_drafts")
    op.drop_table("leads")
    op.drop_table("opportunity_scores")
    op.drop_table("match_scores")
    op.drop_table("evidence_items")
    op.drop_table("candidates")
    op.drop_table("raw_observations")
    op.drop_table("provider_runs")
    op.drop_table("analysis_jobs")
    op.drop_table("source_videos")
    op.drop_table("projects")
    op.drop_table("users")
