"""The public, one-shot scraping API. See Docs/Plans/01-scraping-crawlee.md.

crawlee's request handlers don't return values — results are captured by
closing over a dict inside `fetch()`/`fetch_many()`. Each call builds and runs
a fresh crawler (see `engine.py`); a long-lived shared crawler in the arq
worker's `on_startup` is a documented later optimization, not needed for the
foundation.

Each call also opens its own uniquely-named `RequestQueue` and passes it to
the crawler as `request_manager=`, then drops it when done. This is NOT
optional bookkeeping: crawlee's default (unnamed) request queue is cached
process-globally by storage-client *class* (see `engine.py`'s docstring), so
without this, a second `fetch()` call in the same process — e.g. the next job
in a long-running worker — would silently reuse the first call's finished
queue and process nothing.

Callers never see a bare crawlee exception: `fetch()`/`fetch_many()` always
return a `ScrapeResult`, with `ok=False` and a human-readable `error` on
failure. Use `errors.py`'s typed exceptions only for the hard, load-bearing
failure (`ScrapeFailed` when the browser engine is disabled) — everything else
is reported through the result, not raised, so a batch of URLs can partially
succeed.
"""

from __future__ import annotations

from typing import Any, cast
from uuid import uuid4

from crawlee import Request
from crawlee.crawlers import ParselCrawler, PlaywrightCrawler
from crawlee.errors import SessionError
from crawlee.storage_clients import MemoryStorageClient
from crawlee.storages import RequestQueue

from app.config import settings
from app.infra.logging import get_logger
from app.scraping.engine import build_browser_crawler, build_http_crawler
from app.scraping.errors import ScrapeFailed
from app.scraping.models import Engine, Extractor, ScrapeResult

log = get_logger(__name__)


async def _open_scoped_queue() -> RequestQueue:
    """A fresh, uniquely-named, in-memory queue for exactly one
    `fetch`/`fetch_many` call — see module docstring for why this can't be
    the default queue. `storage_client` must be passed explicitly: leaving it
    out falls back to crawlee's process-global default storage client, which
    is filesystem-backed and would write real files under `./storage/` for
    what's meant to be an ephemeral, in-memory queue."""
    return await RequestQueue.open(
        name=f"scrape-{uuid4().hex}", storage_client=MemoryStorageClient()
    )


def _build_crawler(engine: Engine, queue: RequestQueue) -> ParselCrawler | PlaywrightCrawler:
    if engine == "http":
        return build_http_crawler(request_manager=queue)
    if engine == "browser":
        return build_browser_crawler(request_manager=queue)
    raise ScrapeFailed(f"unknown engine: {engine!r}")


def _describe_error(exc: Exception) -> str:
    if isinstance(exc, SessionError):
        return f"blocked: {exc}"
    return f"{type(exc).__name__}: {exc}"


async def fetch(url: str, extractor: Extractor, *, engine: Engine | None = None) -> ScrapeResult:
    """Scrape a single URL. Never raises — failures come back as `ok=False`."""
    resolved_engine = engine or cast(Engine, settings.scraping_default_engine)
    log.info("scrape.fetch.start", url=url, engine=resolved_engine)
    holder: dict[str, Any] = {}
    error: str | None = None

    queue = await _open_scoped_queue()
    try:
        crawler = _build_crawler(resolved_engine, queue)

        @crawler.router.default_handler
        async def _handler(context: Any) -> None:
            holder.update(await extractor(context))

        @crawler.failed_request_handler
        async def _on_failed(context: Any, exc: Exception) -> None:
            nonlocal error
            error = _describe_error(exc)

        await crawler.run([url])
    except Exception as exc:
        message = _describe_error(exc)
        log.error("scrape.fetch.fail", url=url, engine=resolved_engine, error=message)
        return ScrapeResult(url=url, ok=False, engine=resolved_engine, error=message)
    finally:
        await queue.drop()

    ok = bool(holder) and error is None
    if ok:
        log.info("scrape.fetch.ok", url=url, engine=resolved_engine)
    else:
        log.warning("scrape.fetch.fail", url=url, engine=resolved_engine, error=error)
    return ScrapeResult(url=url, ok=ok, engine=resolved_engine, data=holder, error=error)


async def fetch_many(
    urls: list[str], extractor: Extractor, *, engine: Engine | None = None
) -> list[ScrapeResult]:
    """Scrape a batch of URLs with one crawler instance (shared concurrency
    budget). Order of the returned list matches `urls`, regardless of the
    order pages actually finished in."""
    resolved_engine = engine or cast(Engine, settings.scraping_default_engine)
    log.info("scrape.fetch_many.start", url_count=len(urls), engine=resolved_engine)
    results: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}

    queue = await _open_scoped_queue()
    try:
        crawler = _build_crawler(resolved_engine, queue)

        @crawler.router.default_handler
        async def _handler(context: Any) -> None:
            results[context.request.url] = await extractor(context)

        @crawler.failed_request_handler
        async def _on_failed(context: Any, exc: Exception) -> None:
            errors[context.request.url] = _describe_error(exc)

        requests = [Request.from_url(url, unique_key=url) for url in urls]
        await crawler.run(requests)
    except Exception as exc:
        message = _describe_error(exc)
        log.error(
            "scrape.fetch_many.fail", url_count=len(urls), engine=resolved_engine, error=message
        )
        return [
            ScrapeResult(url=url, ok=False, engine=resolved_engine, error=message) for url in urls
        ]
    finally:
        await queue.drop()

    log.info(
        "scrape.fetch_many.ok",
        url_count=len(urls),
        engine=resolved_engine,
        ok_count=len(results),
    )
    return [
        ScrapeResult(
            url=url,
            ok=url in results,
            engine=resolved_engine,
            data=results.get(url, {}),
            error=errors.get(url),
        )
        for url in urls
    ]
