"""Process 3 — the `media` queue only, at concurrency 1.

Runs FFmpeg, perceptual hashing, audio fingerprinting, OCR, and Whisper. Slow,
CPU-hungry, user-triggered. This is the ONLY process allowed to import
`faster-whisper`, `paddleocr`, or the `[media]` extras — see `pyproject.toml`.
"""

from __future__ import annotations

from arq.connections import RedisSettings

from app.config import settings
from app.infra.logging import configure_logging, get_logger
from app.workers.tasks.analyze_media import analyze_media
from app.workers.tasks.purge_media import purge_expired_media

log = get_logger(__name__)


async def on_startup(ctx: dict) -> None:
    """Whisper is loaded lazily on first job, not here — a cold worker with no
    jobs queued should not pay the model-load cost."""
    configure_logging()
    log.info("worker.startup", queue="media")


async def on_shutdown(ctx: dict) -> None:
    pass


class WorkerSettings:
    functions = [analyze_media, purge_expired_media]
    max_jobs = settings.media_worker_concurrency  # concurrency 1 by default (§2)
    on_startup = on_startup
    on_shutdown = on_shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
