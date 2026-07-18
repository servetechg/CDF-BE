"""Process 2 — the default queue.

Runs the whole find-and-decide pipeline: YouTube metadata -> search ->
hydration -> scoring -> classification. I/O-bound and fast. Never imports
anything from `app.media` or `app.ml` — those belong to `workers.media` only.
"""

from __future__ import annotations

from arq.connections import RedisSettings

from app.config import settings
from app.workers.tasks.analyze_url import analyze_url
from app.workers.tasks.hydrate_candidate import hydrate_candidate
from app.workers.tasks.score_candidates import score_candidates


async def on_startup(ctx: dict) -> None:
    pass


async def on_shutdown(ctx: dict) -> None:
    pass


class WorkerSettings:
    functions = [analyze_url, hydrate_candidate, score_candidates]
    cron_jobs = []  # purge_expired_media is scheduled separately, see §8 retention
    on_startup = on_startup
    on_shutdown = on_shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
