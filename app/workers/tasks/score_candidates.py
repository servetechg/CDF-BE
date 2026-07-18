"""Scoring for a batch of candidates.

Calls `matching.registry` to find which comparisons are possible, then
`scoring.confidence` / `scoring.opportunity` / `scoring.classify`. Pure
function of data already in Postgres/Redis — no network calls (§3, rule 2).
"""

from __future__ import annotations

import uuid


async def score_candidates(ctx: dict, candidate_ids: list[uuid.UUID]) -> None:
    raise NotImplementedError
