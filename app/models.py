"""Pydantic DTOs — the API contract. `web/lib/types.ts` mirrors this file.

These are shapes for request/response bodies, not storage — `database_models.py`
owns storage. A router should never leak an ORM model straight into a response;
it maps it into one of these first.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.enums import (
    Classification,
    DraftTone,
    HydrationSource,
    JobStatus,
    LeadStatus,
    Platform,
    ProviderState,
    ReviewStatus,
    TranscriptSource,
)


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Analyses --------------------------------------------------------------


class AnalysisCreateRequest(BaseModel):
    url: str
    project_id: uuid.UUID | None = None


class AnalysisCreateResponse(BaseModel):
    job_id: uuid.UUID
    status: JobStatus


class SourceVideoOut(ORMModel):
    id: uuid.UUID
    platform: str
    platform_video_id: str
    canonical_url: str
    title: str | None = None
    channel_title: str | None = None
    channel_handle: str | None = None
    published_at: datetime | None = None
    duration_seconds: int | None = None
    thumbnails: dict | None = None
    transcript_source: TranscriptSource | None = None


class ProviderRunOut(ORMModel):
    id: uuid.UUID
    platform: str
    provider: str
    state: ProviderState
    cost_units: float | None = None
    error: dict | None = None


class CandidateOut(ORMModel):
    id: uuid.UUID
    platform: str
    candidate_url: str | None = None
    handle: str | None = None
    hydration_source: HydrationSource | None = None
    evidence_hints: str | None = None
    classification: Classification
    classification_reason: dict | None = None
    review_status: ReviewStatus
    source: str


class AnalysisDetailResponse(BaseModel):
    job: dict
    source_video: SourceVideoOut | None = None
    candidates: list[CandidateOut] = []
    provider_runs: list[ProviderRunOut] = []


class AnalysisListItem(BaseModel):
    job_id: uuid.UUID
    status: JobStatus
    created_at: datetime


class AnalysisListResponse(BaseModel):
    items: list[AnalysisListItem]
    next_cursor: str | None = None


# --- Candidates --------------------------------------------------------------


class CandidatePatchRequest(BaseModel):
    review_status: ReviewStatus


class ManualCandidateRequest(BaseModel):
    url: str
    job_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None


# --- Leads --------------------------------------------------------------


class LeadCreateRequest(BaseModel):
    candidate_id: uuid.UUID
    project_id: uuid.UUID
    notes: str | None = None


class LeadOut(ORMModel):
    id: uuid.UUID
    candidate_id: uuid.UUID | None = None
    status: LeadStatus
    notes: str | None = None
    created_at: datetime
    updated_at: datetime


class LeadPatchRequest(BaseModel):
    status: LeadStatus | None = None
    notes: str | None = None


class LeadListResponse(BaseModel):
    items: list[LeadOut]
    next_cursor: str | None = None


# --- Drafts --------------------------------------------------------------


class DraftCreateRequest(BaseModel):
    tone: DraftTone


class DraftOut(ORMModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    tone: str | None = None
    classification: str | None = None
    body: str
    engine: str


class DraftUpdateRequest(BaseModel):
    body: str


# --- Media --------------------------------------------------------------


class MediaAnalyzeRequest(BaseModel):
    consent: dict


class MediaAssetOut(ORMModel):
    id: uuid.UUID
    status: str
    size_bytes: int | None = None
    videohash: str | None = None


# --- Providers / health --------------------------------------------------------------


class ProviderStatusResponse(BaseModel):
    youtube: dict
    serper: dict
    brave: dict
    searxng: dict


class ProviderConfigRequest(BaseModel):
    provider: Platform | str
    enabled: bool
