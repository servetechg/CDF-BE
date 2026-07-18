"""Budget-aware fallback chain. See §5.3.

Running out of search budget is NOT an error — it's a fact the user is
entitled to know. Silently returning partial results as if they were
everything is not acceptable; the caller records `rate_limited`, not `failed`,
on the `provider_runs` row for whichever backends were exhausted.
"""

from __future__ import annotations

from app.discovery.dedupe import dedupe
from app.discovery.serp import brave, searxng, serper
from app.discovery.serp.base import QuotaError, RateLimited, SerpResult, TransientError
from app.enums import SerpBackend

SEARCH_BACKENDS = [SerpBackend.SERPER, SerpBackend.BRAVE, SerpBackend.SEARXNG]

_CLIENTS = {
    SerpBackend.SERPER: serper,
    SerpBackend.BRAVE: brave,
    SerpBackend.SEARXNG: searxng,
}


class Budget:
    """Per-job, Redis-backed budget tracker. Exhaustion is remembered for the
    window so subsequent queries in the same job skip straight past it."""

    def exhausted(self, backend: SerpBackend) -> bool:
        raise NotImplementedError

    def charge(self, backend: SerpBackend, cost: int) -> None:
        raise NotImplementedError

    def mark_exhausted(self, backend: SerpBackend) -> None:
        raise NotImplementedError


async def _backoff() -> None:
    raise NotImplementedError


async def serp(query: str, budget: Budget) -> list[str]:
    for backend in SEARCH_BACKENDS:
        if budget.exhausted(backend):
            continue  # skip, don't fail
        try:
            results: list[SerpResult] = await _CLIENTS[backend].search(query, num=10)
            budget.charge(backend, cost=1)
            return dedupe([r.url for r in results])
        except (QuotaError, RateLimited):
            budget.mark_exhausted(backend)  # remembered in Redis for the window
            continue
        except TransientError:
            await _backoff()
            continue
    return []  # everything exhausted -> thin candidate set, and we SAY SO in provider_runs
