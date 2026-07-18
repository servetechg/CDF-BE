"""Opportunity — "is this worth acting on?" A DIFFERENT question, DIFFERENT
factors from confidence. See §7.2. NEVER blended with confidence into one
number — a 95-confidence repost on a dead account is a certain finding of no
value, and averaging destroys both pieces of information.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class OpportunityInputs:
    distribution_gap: bool  # no official account on this platform
    repost_views: int
    repost_likes: int
    contactable: bool  # reachable handle, bio link, open DM
    days_since_repost: int
    platform_priority: float  # configurable per campaign


def opportunity_score(inputs: OpportunityInputs) -> int:
    raise NotImplementedError
