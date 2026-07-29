#!/usr/bin/env python3
"""Smoke-test the app/scraping/ foundation against a real URL.

Proves the wiring end to end: config -> engine factory -> crawlee -> extractor
-> ScrapeResult. See Docs/Plans/01-scraping-crawlee.md, Step 4.

Usage:
    uv run python scripts/scrape_smoke.py https://example.com --engine http
    uv run python scripts/scrape_smoke.py https://example.com --engine browser
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any
from uuid import uuid4

from app.infra.logging import bind_run, configure_logging
from app.scraping import Engine, ScrapeResult, fetch


async def _extract_http(context: Any) -> dict[str, str]:
    title = context.selector.xpath("//title/text()").get() or ""
    return {"title": title.strip()}


async def _extract_browser(context: Any) -> dict[str, str]:
    title = await context.page.title()
    return {"title": title.strip()}


async def _run(url: str, engine: Engine) -> ScrapeResult:
    extractor = _extract_http if engine == "http" else _extract_browser
    return await fetch(url, extractor, engine=engine)


def main() -> int:
    configure_logging()
    bind_run(uuid4().hex[:12])

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="URL to scrape")
    parser.add_argument(
        "--engine",
        choices=["http", "browser"],
        default="http",
        help="scraping engine (default: http)",
    )
    args = parser.parse_args()

    result = asyncio.run(_run(args.url, args.engine))

    print(f"url:    {result.url}")
    print(f"engine: {result.engine}")
    print(f"ok:     {result.ok}")
    print(f"data:   {result.data}")
    if result.error:
        print(f"error:  {result.error}")

    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
