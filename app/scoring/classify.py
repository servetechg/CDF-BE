"""The six-way decision. See §7.4.

Two rules worth repeating in code, not just prose:
  - A verification badge does NOT make an account official. "Official" means
    the handle matches the YouTube channel handle or a user-confirmed account.
  - A lone thumbnail match can never exceed `possible_repost` — pHash throws
    occasional false positives, so it always needs a corroborating signal.

`unknown` is a first-class answer (thin hydration), not a failure.
"""

from __future__ import annotations

from app.enums import Classification
from app.matching.registry import Evidence
from app.scoring.confidence import Score


def classify(confidence: Score, ev: Evidence, handle_is_official_ish: bool) -> Classification:
    raise NotImplementedError
