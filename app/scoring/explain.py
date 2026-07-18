"""Serialize factors -> evidence_items + the JSONB `factors` breakdown. See §7.5.

`raw_value` is kept alongside `normalized_value` deliberately — "Hamming
distance 6" is auditable in a way a normalized 0.81 is not.
"""

from __future__ import annotations

from app.scoring.confidence import Score


def to_factor_breakdown(
    score: Score, raw_values: dict[str, object], evidence_refs: dict[str, str]
) -> list[dict]:
    """Returns the `match_scores.factors` JSONB shape:
    `[{name, raw_value, normalized_value, weight, contribution, evidence_ref}]`.
    """
    raise NotImplementedError
