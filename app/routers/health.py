"""Liveness + readiness. `GET /api/health` lives on `main.py` for the compose
healthcheck; `GET /api/ready` lives here since it needs the DB/Redis deps.
"""

from __future__ import annotations

from fastapi import APIRouter, Response

from app import db

router = APIRouter(tags=["health"])


@router.get("/api/ready")
async def ready() -> Response:
    """Checks Postgres + Redis. 200 if both are reachable, 503 otherwise."""
    try:
        await db.ping()
    except Exception:
        return Response(status_code=503)
    return Response(status_code=200)
