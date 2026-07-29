"""Process 1 — the REST boundary.

Skeleton only: enough for the `api` console script, the Dockerfile CMD, and the
compose healthcheck to be real. Routers, DTOs, and the job lifecycle land on top
of this.
"""

from __future__ import annotations

import os

from fastapi import FastAPI

from app.infra.logging import configure_logging
from app.routers import analyses, candidates, drafts, health, leads, media, providers

configure_logging()

app = FastAPI(title="Creator Distribution Finder API", version="0.1.0")

app.include_router(health.router)
app.include_router(analyses.router)
app.include_router(candidates.router)
app.include_router(leads.router)
app.include_router(drafts.router)
app.include_router(media.router)
app.include_router(providers.router)


@app.get("/api/health")
def health_check() -> dict[str, str]:
    """Liveness. Readiness (`/api/ready`) also checks Postgres and Redis."""
    return {"status": "ok"}


def run() -> None:
    """The `api` entrypoint: `uv run api`, and the image CMD."""
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
        reload=os.getenv("RELOAD", "false").lower() == "true",
    )
