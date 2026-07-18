"""Grey-tier page scraping, built on crawlee. See Docs/Plans/01-scraping-crawlee.md.

This is the third — and only other — module (besides `platforms/` and
`discovery/serp/`) allowed to open a socket to the outside world (§3). Nothing
outside this package should import `crawlee` directly.

Two engines, selected per call or via `SCRAPING_DEFAULT_ENGINE`:
  - `"http"`    — TLS/JA3 Chrome-impersonating HTTP client. MEDIUM risk (§9). Default.
  - `"browser"` — real Playwright browser + fingerprinting + proxies. HIGH risk
    (§9). Flag-gated off by default via `ENABLE_BROWSER_SCRAPING`.
"""

from __future__ import annotations

from app.scraping.download import download_to_storage
from app.scraping.errors import ScrapeBlocked, ScrapeError, ScrapeFailed, ScrapeTimeout
from app.scraping.models import Engine, Extractor, ScrapeResult
from app.scraping.scraper import fetch, fetch_many

__all__ = [
    "Engine",
    "Extractor",
    "ScrapeBlocked",
    "ScrapeError",
    "ScrapeFailed",
    "ScrapeResult",
    "ScrapeTimeout",
    "download_to_storage",
    "fetch",
    "fetch_many",
]
