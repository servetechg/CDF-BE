"""Process 2 — the default queue.

Runs the whole find-and-decide pipeline: YouTube metadata -> search ->
hydration -> scoring -> classification. I/O-bound and fast. Never imports
anything from `app.media` or `app.ml` — those belong to `workers.media` only.
"""

from __future__ import annotations

from arq import cron
from arq.connections import RedisSettings

from app.config import settings
from app.infra.logging import configure_logging, get_logger
from app.workers.tasks.analyze_url import analyze_url
from app.workers.tasks.hydrate_candidate import hydrate_candidate
from app.workers.tasks.score_candidates import score_candidates
from app.workers.tasks.update_ytdlp import update_ytdlp

log = get_logger(__name__)


async def on_startup(ctx: dict) -> None:
    configure_logging()
    log.info("worker.startup", queue="default")


async def on_shutdown(ctx: dict) -> None:
    pass


class WorkerSettings:
    functions = [analyze_url, hydrate_candidate, score_candidates, update_ytdlp]
    # purge_expired_media is scheduled separately, see §8 retention.
    # update_ytdlp: daily nightly pull — see Docs/Plans/04-ytdlp-download.md.
    cron_jobs = [cron(update_ytdlp, hour=3, minute=0)]
    on_startup = on_startup
    on_shutdown = on_shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    # Docs/Plans/09: a ~500-candidate run (search + hydrate + download + score,
    # all batched/concurrent but still real network I/O) takes 45-90 minutes —
    # arq's default 300s job_timeout would kill it mid-run. max_jobs kept low
    # since a handful of concurrent full runs already saturates SearXNG/yt-dlp.
    job_timeout = 7200
    max_jobs = 2
