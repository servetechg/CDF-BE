"""Serialize factors -> evidence_items + the JSONB `factors` breakdown. See §7.5.

`raw_value` is kept alongside `normalized_value` deliberately — "Hamming
distance 6" is auditable in a way a normalized 0.81 is not.
"""

from __future__ import annotations

from typing import Any

from app.scoring.confidence import Score


def to_factor_breakdown(
    score: Score, raw_values: dict[str, object], evidence_refs: dict[str, str]
) -> list[dict[str, Any]]:
    """Returns the `match_scores.factors` JSONB shape:
    `[{name, raw_value, normalized_value, weight, contribution, evidence_ref}]`.

    `contribution` is this factor's share of the final 0-100 confidence value
    (i.e. what `confidence.py` actually did with it: `100 * normalized *
    weight / total_weight`) — an auditor should be able to see not just that
    a signal fired, but how much of the final number it was responsible for.
    """
    total_weight = sum(weight for _, _, weight in score.factors)
    breakdown: list[dict[str, Any]] = []
    for name, normalized_value, weight in score.factors:
        contribution = 100 * normalized_value * weight / total_weight if total_weight else 0.0
        breakdown.append(
            {
                "name": name,
                "raw_value": raw_values.get(name),
                "normalized_value": normalized_value,
                "weight": weight,
                "contribution": round(contribution, 2),
                "evidence_ref": evidence_refs.get(name),
            }
        )
    return breakdown
