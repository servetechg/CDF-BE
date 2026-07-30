"""structlog + stdlib logging: readable console + rotating JSON files, one call
fans out to both. Env-controlled (Docs/Plans/05-observability-logging.md).
Public API: configure_logging(), get_logger(), bind_run(), clear_run().
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from collections.abc import Mapping, MutableMapping
from typing import Any

import structlog
from structlog.contextvars import bind_contextvars, clear_contextvars, merge_contextvars
from structlog.types import Processor

from app.config import settings

_PII_KEYS = {
    "email", "phone", "api_key", "access_token", "password", "cookie", "authorization",
    # Docs/Plans/08. Deliberately NOT a bare "key": that field name is already
    # used for non-secret MinIO object keys (`storage.upload.ok key=...`), and
    # redacting those would quietly destroy useful debugging output.
    "gemini_api_key", "token", "secret",
}
_configured = False


def _scrub_pii(
    logger: object, method_name: str, event_dict: MutableMapping[str, Any]
) -> Mapping[str, Any]:
    for key in list(event_dict):
        if key.lower() in _PII_KEYS:
            event_dict[key] = "***"
    return event_dict


def configure_logging() -> None:
    """Idempotent. Call once per process at startup (api/worker/media/scripts)."""
    global _configured
    if _configured:
        return

    shared: list[Processor] = [
        merge_contextvars,  # injects run_id and any other bound context
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        _scrub_pii,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,  # renders exc_info=True nicely
    ]
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    console_formatter = structlog.stdlib.ProcessorFormatter(
        processor=structlog.dev.ConsoleRenderer(colors=True),
        foreign_pre_chain=shared,
    )
    json_formatter = structlog.stdlib.ProcessorFormatter(
        processor=structlog.processors.JSONRenderer(),
        foreign_pre_chain=shared,
    )
    terminal_formatter = console_formatter if settings.log_format == "console" else json_formatter

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(settings.log_level.upper())

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setFormatter(terminal_formatter)
    root.addHandler(stream_handler)

    if settings.log_to_file:
        os.makedirs(settings.log_dir, exist_ok=True)

        file_handler = logging.handlers.RotatingFileHandler(
            os.path.join(settings.log_dir, "cdf.log"),
            maxBytes=settings.log_file_max_bytes,
            backupCount=settings.log_file_backups,
        )
        file_handler.setFormatter(json_formatter)  # files are always JSON
        root.addHandler(file_handler)

        error_handler = logging.handlers.RotatingFileHandler(
            os.path.join(settings.log_dir, "cdf.errors.log"),
            maxBytes=settings.log_file_max_bytes,
            backupCount=settings.log_file_backups,
        )
        error_handler.setLevel(logging.WARNING)  # failures-only file
        error_handler.setFormatter(json_formatter)
        root.addHandler(error_handler)

    # Quiet noisy third-party libraries unless we're in DEBUG (where seeing
    # everything, including their internals, is the point).
    third_party_level = (
        "INFO" if settings.log_level.upper() == "DEBUG" else settings.log_third_party_level.upper()
    )
    for name in (
        "crawlee",
        # crawlee's crawler classes log under `logging.getLogger(ClassName)`,
        # NOT under the "crawlee" namespace, so they need to be listed by name
        # (see crawlee/crawlers/_abstract_http/_abstract_http_crawler.py).
        "ParselCrawler",
        "BeautifulSoupCrawler",
        "HttpCrawler",
        "PlaywrightCrawler",
        "AdaptivePlaywrightCrawler",
        "BasicCrawler",
        "httpx",
        "httpcore",
        "boto3",
        "botocore",
        "urllib3",
        "asyncio",
        "yt_dlp",
        "playwright",
    ):
        logging.getLogger(name).setLevel(third_party_level)

    # crawlee logs "Request ... failed and reached maximum retries" at ERROR
    # with a full multi-page traceback. For us that is an EXPECTED, handled
    # outcome — a blocked page — and `scraping/scraper.py` already records it
    # as a concise structured `scrape.fetch.fail`, with `hydrate.scraper.*`
    # on top. Left at ERROR the duplicate tracebacks dominate the log file
    # (measured: ~113 of them, tens of thousands of lines, in one run) and
    # bury the pipeline events you actually read. Suppressed unless DEBUG.
    if settings.log_level.upper() != "DEBUG":
        for name in (
            "crawlee.crawlers._playwright._playwright_crawler",
            "crawlee.crawlers._basic._basic_crawler",
            "crawlee._autoscaling.autoscaled_pool",
        ):
            logging.getLogger(name).setLevel(logging.CRITICAL)

    _configured = True


def get_logger(*args: Any, **kwargs: Any) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(*args, **kwargs)


def bind_run(run_id: str, **kwargs: Any) -> None:
    """Start a correlated run — every subsequent log line in this context
    carries `run_id` (+ any extra kwargs), so one run can be grepped end to end."""
    clear_contextvars()
    bind_contextvars(run_id=run_id, **kwargs)


def clear_run() -> None:
    clear_contextvars()
