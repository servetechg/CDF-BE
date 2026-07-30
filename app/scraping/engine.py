"""Crawler factory — the only place `app.config.settings` meets crawlee.
See Docs/Plans/01-scraping-crawlee.md, Step 2.

Two engines:
  - `build_http_crawler()`  — MEDIUM risk (§9). TLS/JA3 Chrome-impersonating
    HTTP client, no browser, no fingerprinting. Always available.
  - `build_browser_crawler()` — HIGH risk (§9). Real Playwright browser with
    fingerprinting, session pool, and block-retry all on by default. Refuses
    to build unless `ENABLE_BROWSER_SCRAPING=true`.

Each call builds a fresh crawler with its own `MemoryStorageClient`. That alone
is NOT enough isolation, though: crawlee's `StorageInstanceManager` is a
process-global singleton, and the default (unnamed) request queue it hands out
is cached by a key derived from the storage client's *class*, not the
instance — so two separate `MemoryStorageClient()` objects still collide on
the same cached queue. Concretely: without a distinct `request_manager`, a
second `fetch()` call in the same process can silently reuse the first call's
already-"finished" queue and process nothing. `scraper.py` works around this
by opening a uniquely-named `RequestQueue` per call and passing it in here.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from crawlee import ConcurrencySettings
from crawlee.crawlers import ParselCrawler, PlaywrightCrawler
from crawlee.http_clients import CurlImpersonateHttpClient
from crawlee.proxy_configuration import ProxyConfiguration
from crawlee.request_loaders import RequestManager
from crawlee.storage_clients import MemoryStorageClient

from app.config import settings
from app.scraping.errors import ScrapeFailed


def _concurrency() -> ConcurrencySettings:
    return ConcurrencySettings(
        desired_concurrency=settings.scraping_desired_concurrency,
        max_concurrency=settings.scraping_max_concurrency,
        max_tasks_per_minute=settings.scraping_max_tasks_per_minute,
    )


def _common_kwargs(request_manager: RequestManager | None) -> dict[str, Any]:
    """Shared constructor kwargs for both engines. `proxy_configuration` and
    `request_manager` are only included when set — crawlee's per-crawler
    option TypedDicts declare both `NotRequired[...]` (no `| None`), so
    passing `None` explicitly fails typechecking even though it's the same as
    omitting the key at runtime."""
    kwargs: dict[str, Any] = {
        "storage_client": MemoryStorageClient(),
        "concurrency_settings": _concurrency(),
        "max_request_retries": settings.scraping_max_retries,
        "request_handler_timeout": timedelta(seconds=settings.scraping_timeout_seconds),
    }
    if settings.scraping_proxy_urls:
        kwargs["proxy_configuration"] = ProxyConfiguration(
            proxy_urls=list(settings.scraping_proxy_urls)
        )
    if request_manager is not None:
        kwargs["request_manager"] = request_manager
    return kwargs


def build_http_crawler(*, request_manager: RequestManager | None = None) -> ParselCrawler:
    """MEDIUM-risk engine: TLS/JA3 Chrome impersonation, no browser."""
    return ParselCrawler(
        http_client=CurlImpersonateHttpClient(), **_common_kwargs(request_manager)
    )


def build_browser_crawler(*, request_manager: RequestManager | None = None) -> PlaywrightCrawler:
    """HIGH-risk engine: real Playwright browser + fingerprinting. Flag-gated —
    raises `ScrapeFailed` rather than silently falling back, so a misconfigured
    deployment fails loudly instead of quietly downgrading to a weaker engine.
    """
    if not settings.enable_browser_scraping:
        raise ScrapeFailed("browser scraping disabled (ENABLE_BROWSER_SCRAPING=false)")
    return PlaywrightCrawler(
        headless=settings.scraping_browser_headless,
        browser_type="chromium",
        # Ubuntu 23.10+ (and Docker without --cap-add SYS_ADMIN) restricts
        # unprivileged user namespaces via AppArmor, so Chromium's sandbox
        # cannot initialise and EVERY launch dies with "No usable sandbox!".
        # Found live: 111 launch attempts in one run, 100% failure, each
        # emitting a multi-page traceback. We are already driving a headless
        # browser at pages we chose, in a trusted process — the sandbox is
        # protecting us from content we're deliberately fetching anyway.
        browser_launch_options={"chromium_sandbox": settings.scraping_browser_sandbox},
        # fingerprinting, retry_on_blocked, and SessionPool are on by default.
        **_common_kwargs(request_manager),
    )
