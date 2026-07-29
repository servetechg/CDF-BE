"""Self-hosted SearXNG backend. Unlimited — you only pay for the server.
Aggregates 70+ engines and carries the bulk of search volume. Quality varies,
and upstream engines CAPTCHA datacenter IPs, so hosting location matters. The
workhorse (§5.3). Requires `search.formats: [html, json]` in `settings.yml`.
See Docs/Plans/03-search-and-hydrate-pipeline.md and Docs/Plans/09 (pagination
to reach ~100 results/query).
"""

from __future__ import annotations

import asyncio

import httpx

from app.config import settings
from app.discovery.serp.base import SerpResult
from app.infra.http import get_client
from app.infra.logging import get_logger

log = get_logger(__name__)


async def _fetch_page(query: str, pageno: int) -> list[SerpResult]:
    """One SearXNG page. Never raises — a transient blip costs one page, not
    the whole query."""
    try:
        resp = await get_client().get(
            f"{settings.searxng_url.rstrip('/')}/search",
            params={"q": query, "format": "json", "pageno": str(pageno)},
            timeout=20.0,
        )
    except httpx.HTTPError as exc:
        log.error("serp.page.fail", query=query, pageno=pageno, error=str(exc))
        return []
    if resp.status_code != 200:
        log.error(
            "serp.page.fail", query=query, pageno=pageno, status_code=resp.status_code
        )
        return []
    try:
        data = resp.json()
    except ValueError as exc:
        log.error("serp.page.fail", query=query, pageno=pageno, error=f"invalid json: {exc}")
        return []
    return [
        SerpResult(
            url=r["url"],
            title=r.get("title"),
            snippet=r.get("content"),
            page=pageno,
            engine=(r.get("engine") or (r.get("engines") or [None])[0]),
        )
        for r in data.get("results", [])
        if r.get("url")
    ]


async def search(
    query: str, num: int | None = None, *, max_pages: int | None = None
) -> list[SerpResult]:
    """Pages until `num` unique URLs are collected or the pages run dry.

    SearXNG has no per-request result-count parameter — volume comes only from
    `pageno`. Upstream engines routinely stop producing new URLs after a
    handful of pages, so hitting the target is best-effort by design;
    `serp.query.yield` records what we ACTUALLY got, which is the number to
    tune against (see Docs/Plans/09).
    """
    target = num if num is not None else settings.serp_results_per_query
    pages = max_pages or settings.serp_max_pages
    seen: set[str] = set()
    out: list[SerpResult] = []
    empty_streak = 0

    log.info("serp.search.start", query=query, backend="searxng", target=target, max_pages=pages)
    for pageno in range(1, pages + 1):
        page = await _fetch_page(query, pageno)
        fresh = [r for r in page if r.url not in seen]
        for r in fresh:
            seen.add(r.url)
            r.rank = len(out) + 1
            out.append(r)
        log.info(
            "serp.page.ok", query=query, pageno=pageno,
            returned=len(page), new=len(fresh), total=len(out),
        )

        if not fresh:
            empty_streak += 1
            if empty_streak >= settings.serp_stop_after_empty_pages:
                log.info(
                    "serp.pagination.exhausted", query=query, last_page=pageno, total=len(out)
                )
                break
        else:
            empty_streak = 0

        if len(out) >= target:
            break
        if pageno < pages:
            await asyncio.sleep(settings.serp_page_delay_seconds)

    result = out[:target]
    log.info(
        "serp.query.yield", query=query, backend="searxng",
        got=len(result), target=target, shortfall=max(0, target - len(result)),
    )
    if not result:
        log.warning("serp.search.empty", query=query, backend="searxng")
    return result
