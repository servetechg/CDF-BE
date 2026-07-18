"""Candidate review actions + manual entry. See §10.

`discovery/` produces candidates as `classification = 'unknown'`; only
`scoring/` may change that column (§3, structural rule 3). This router never
writes `classification` directly — it enqueues a rescore instead.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import CandidateOut, CandidatePatchRequest, ManualCandidateRequest

router = APIRouter(tags=["candidates"])


@router.get("/api/analyses/{job_id}/candidates")
async def list_candidates(job_id: uuid.UUID, session: AsyncSession = Depends(get_db)) -> dict:
    return {"items": []}


@router.patch("/api/candidates/{candidate_id}", response_model=CandidateOut)
async def patch_candidate(
    candidate_id: uuid.UUID, body: CandidatePatchRequest, session: AsyncSession = Depends(get_db)
) -> CandidateOut:
    raise NotImplementedError


@router.post("/api/candidates:manual", status_code=201, response_model=CandidateOut)
async def create_manual_candidate(
    body: ManualCandidateRequest, session: AsyncSession = Depends(get_db)
) -> CandidateOut:
    raise NotImplementedError


@router.post("/api/candidates/{candidate_id}:rescore", status_code=202)
async def rescore_candidate(
    candidate_id: uuid.UUID, session: AsyncSession = Depends(get_db)
) -> dict:
    """Re-runs scoring, e.g. after a `SCORE_VERSION` bump. Never mutates the
    prior `match_scores` row — writes a new one (§7.5)."""
    raise NotImplementedError
