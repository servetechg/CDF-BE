"""Brave Search API backend. Free tier eliminated Feb 2026 — $5/month of
credits, ~1,000 queries, and overages bill with no cap. Constrained secondary;
hard-capped by the per-job budget. See §5.3.
"""

from __future__ import annotations

from app.discovery.serp.base import SerpResult


async def search(query: str, num: int = 10) -> list[SerpResult]:
    raise NotImplementedError
