"""Typed scraping failures. See Docs/Plans/01-scraping-crawlee.md.

Consistent with `platforms/base.py`'s contract: a caller either gets a real
result or a typed error — never a bare exception from a third-party library.
"""

from __future__ import annotations


class ScrapeError(Exception):
    """Base class for every error this module raises."""


class ScrapeBlocked(ScrapeError):
    """The target blocked us — maps crawlee's `SessionError` (bad status code,
    a CAPTCHA/block page detected by content). Retriable with a fresh session
    or a different engine/proxy, not a hard failure."""


class ScrapeTimeout(ScrapeError):
    """The crawl didn't finish within `SCRAPING_TIMEOUT_SECONDS`."""


class ScrapeFailed(ScrapeError):
    """Anything else: disabled engine, size cap exceeded, unexpected crawler
    exception. Always carries a human-readable reason."""
