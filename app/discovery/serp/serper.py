"""Serper.dev backend. 2,500 credits as a ONE-TIME grant, not monthly — that's
~138 jobs, forever, at ~18 searches/job. Hoard it: reserved for the single
highest-value query per platform (query #1 in the battery). See §5.3.
"""

from __future__ import annotations

from app.discovery.serp.base import SerpResult


async def search(query: str, num: int = 10) -> list[SerpResult]:
    raise NotImplementedError
