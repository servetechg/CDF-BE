"""Quota/budget status, provider on/off toggles. See §10 and §14."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import ProviderConfigRequest, ProviderStatusResponse

router = APIRouter(prefix="/api/providers", tags=["providers"])


@router.get("/status", response_model=ProviderStatusResponse)
async def provider_status(session: AsyncSession = Depends(get_db)) -> ProviderStatusResponse:
    return ProviderStatusResponse(
        youtube={"quota_used": 0, "quota_limit": 0},
        serper={"credits_left": 0},
        brave={},
        searxng={},
    )


@router.patch("/config")
async def patch_provider_config(
    body: ProviderConfigRequest, session: AsyncSession = Depends(get_db)
) -> dict:
    raise NotImplementedError
