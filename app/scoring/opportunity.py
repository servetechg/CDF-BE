"""Opportunity — "is this worth acting on?" A DIFFERENT question, DIFFERENT
factors from confidence. See §7.2. NEVER blended with confidence into one
number — a 95-confidence repost on a dead account is a certain finding of no
value, and averaging destroys both pieces of information.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class OpportunityInputs:
    distribution_gap: bool  # no official account on this platform
    repost_views: int
    repost_likes: int
    contactable: bool  # reachable handle, bio link, open DM
    days_since_repost: int
    platform_priority: float  # configurable per campaign, 0..1
    # Docs/Plans/09: comment/share counts only became reliably available once
    # the yt-dlp hydration payload was widened (previously only the
    # frequently-blocked HTML scraper carried them). Default 0 keeps old
    # callers (e.g. a cached RawObservation without these fields) working.
    repost_comments: int = 0
    repost_shares: int = 0


def opportunity_score(inputs: OpportunityInputs) -> int:
    """0-100, four additive components, log-scaled engagement so a viral
    repost doesn't dominate the number, scaled by campaign platform priority.
    Deliberately simple/legible over "clever" — every component here is
    something a human reviewing a lead can sanity-check by eye."""
    score = 0.0

    if inputs.distribution_gap:
        score += 35.0  # the single biggest driver — a real gap to fill

    # Shares are the strongest organic-reach proxy on TikTok, comments the
    # next strongest (both require more effort than a view/like) — weighted
    # accordingly (Docs/Plans/09).
    engagement = (
        inputs.repost_views
        + 5 * inputs.repost_likes
        + 10 * inputs.repost_comments
        + 15 * inputs.repost_shares
    )
    if engagement > 0:
        score += min(30.0, 5.0 * math.log10(engagement + 1))

    if inputs.contactable:
        score += 20.0

    if inputs.days_since_repost <= 7:
        score += 15.0
    elif inputs.days_since_repost < 90:
        score += 15.0 * (1 - (inputs.days_since_repost - 7) / 83)

    priority = max(0.0, min(1.0, inputs.platform_priority))
    score *= priority

    return max(0, min(100, round(score)))
