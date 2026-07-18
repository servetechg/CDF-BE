"""The nine `provider_runs` states. See §5.5.

    pending -> running -+-> succeeded     we got results
                         +-> partial       some pages failed, but usable results
                         +-> empty         the provider worked and found nothing — a real answer
                         +-> failed        broken -> pending (retry, up to max_tries)
                         +-> rate_limited  out of budget/quota -> pending (after backoff)
                         +-> skipped       disabled by a flag, or ineligible
                         +-> cancelled     the job was aborted

The distinction that matters is `empty` vs `failed` — conflating "we searched
and found nothing" with "our search broke" is how a product loses trust.
"""

from __future__ import annotations

import uuid

from app.enums import ProviderState

VALID_TRANSITIONS: dict[ProviderState, set[ProviderState]] = {
    ProviderState.PENDING: {ProviderState.RUNNING, ProviderState.CANCELLED, ProviderState.SKIPPED},
    ProviderState.RUNNING: {
        ProviderState.SUCCEEDED,
        ProviderState.PARTIAL,
        ProviderState.EMPTY,
        ProviderState.FAILED,
        ProviderState.RATE_LIMITED,
        ProviderState.CANCELLED,
    },
    ProviderState.FAILED: {ProviderState.PENDING},  # retry, up to max_tries
    ProviderState.RATE_LIMITED: {ProviderState.PENDING},  # retry, after backoff
    ProviderState.SUCCEEDED: set(),
    ProviderState.PARTIAL: set(),
    ProviderState.EMPTY: set(),
    ProviderState.SKIPPED: set(),
    ProviderState.CANCELLED: set(),
}


async def transition(provider_run_id: uuid.UUID, to: ProviderState) -> None:
    raise NotImplementedError
