"""Outreach draft generation + editing. Templates, never an LLM — see §13."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import DraftCreateRequest, DraftOut, DraftUpdateRequest

router = APIRouter(tags=["drafts"])


@router.post("/api/leads/{lead_id}/drafts", status_code=201, response_model=DraftOut)
async def create_draft(
    lead_id: uuid.UUID, body: DraftCreateRequest, session: AsyncSession = Depends(get_db)
) -> DraftOut:
    raise NotImplementedError


@router.get("/api/leads/{lead_id}/drafts")
async def list_drafts(lead_id: uuid.UUID, session: AsyncSession = Depends(get_db)) -> dict:
    return {"items": []}


@router.put("/api/drafts/{draft_id}", response_model=DraftOut)
async def update_draft(
    draft_id: uuid.UUID, body: DraftUpdateRequest, session: AsyncSession = Depends(get_db)
) -> DraftOut:
    """The user always has final say — this is how they edit the hedge away
    from a template default, never how the system overclaims for them."""
    raise NotImplementedError
