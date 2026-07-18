"""POST /api/analyses, GET /api/analyses/{id}, GET /api/analyses.

Validates input and enqueues `workers.tasks.analyze_url`; does no heavy work
itself. Milestone 1B: routes exist, job creation is wired, the pipeline behind
them is still stubbed.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import (
    AnalysisCreateRequest,
    AnalysisCreateResponse,
    AnalysisDetailResponse,
    AnalysisListResponse,
)

router = APIRouter(prefix="/api/analyses", tags=["analyses"])


@router.post("", status_code=202, response_model=AnalysisCreateResponse)
async def create_analysis(
    body: AnalysisCreateRequest, session: AsyncSession = Depends(get_db)
) -> AnalysisCreateResponse:
    """400 on an invalid URL; 404 if the video is private/deleted (caught before
    a job row is ever created — see `ingest.url_parser` and §4.1)."""
    raise NotImplementedError


@router.get("/{job_id}", response_model=AnalysisDetailResponse)
async def get_analysis(
    job_id: uuid.UUID, session: AsyncSession = Depends(get_db)
) -> AnalysisDetailResponse:
    raise HTTPException(status_code=404, detail="not found")


@router.get("", response_model=AnalysisListResponse)
async def list_analyses(
    project_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = 20,
    cursor: str | None = None,
    session: AsyncSession = Depends(get_db),
) -> AnalysisListResponse:
    return AnalysisListResponse(items=[], next_cursor=None)
