"""Trigger deep analysis; check status; delete. See §8 and §10.

Enqueues onto the `media` queue only — this router never touches FFmpeg,
Whisper, or the object store directly.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import MediaAnalyzeRequest, MediaAssetOut

router = APIRouter(prefix="/api/media", tags=["media"])


@router.post("/{candidate_id}:analyze", status_code=202)
async def analyze_media(
    candidate_id: uuid.UUID, body: MediaAnalyzeRequest, session: AsyncSession = Depends(get_db)
) -> dict:
    """400 without consent — `media_assets.consent` is `NOT NULL` and this is
    the hard stop that enforces it (§8)."""
    if not body.consent:
        raise HTTPException(status_code=400, detail="consent required")
    raise NotImplementedError


@router.get("/{media_id}", response_model=MediaAssetOut)
async def get_media(media_id: uuid.UUID, session: AsyncSession = Depends(get_db)) -> MediaAssetOut:
    raise HTTPException(status_code=404, detail="not found")


@router.delete("/{media_id}", status_code=204)
async def delete_media(media_id: uuid.UUID, session: AsyncSession = Depends(get_db)) -> None:
    raise NotImplementedError
