"""Lead CRUD. See §10."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import LeadCreateRequest, LeadListResponse, LeadOut, LeadPatchRequest

router = APIRouter(prefix="/api/leads", tags=["leads"])


@router.post("", status_code=201, response_model=LeadOut)
async def create_lead(body: LeadCreateRequest, session: AsyncSession = Depends(get_db)) -> LeadOut:
    """409 on a duplicate (project_id, candidate_id) pair."""
    raise NotImplementedError


@router.get("", response_model=LeadListResponse)
async def list_leads(
    project_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = 20,
    cursor: str | None = None,
    session: AsyncSession = Depends(get_db),
) -> LeadListResponse:
    return LeadListResponse(items=[], next_cursor=None)


@router.patch("/{lead_id}", response_model=LeadOut)
async def patch_lead(
    lead_id: uuid.UUID, body: LeadPatchRequest, session: AsyncSession = Depends(get_db)
) -> LeadOut:
    raise NotImplementedError


@router.delete("/{lead_id}", status_code=204)
async def delete_lead(lead_id: uuid.UUID, session: AsyncSession = Depends(get_db)) -> None:
    raise NotImplementedError
