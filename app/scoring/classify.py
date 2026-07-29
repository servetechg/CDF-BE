"""The six-way decision. See §7.4.

Three rules worth repeating in code, not just prose:
  - A verification badge does NOT make an account official. "Official" means
    the handle matches the YouTube channel handle or a user-confirmed account.
  - A lone thumbnail match can never exceed `possible_repost` — pHash throws
    occasional false positives, so it always needs a corroborating signal.
  - A lone entity match can never exceed `possible_repost` either
    (Docs/Plans/08) — one shared proper noun ("Portugal") is a coincidence,
    not evidence, and `entity_overlap` renormalizes to a high score when it
    is the only signal present.

`unknown` is a first-class answer (thin hydration), not a failure.
"""

from __future__ import annotations

from app.enums import Classification, EvidenceKind
from app.matching.registry import Evidence, available_signals
from app.scoring.confidence import Score

_STRONG = 70  # confident enough to call it a repost/official outright
_MODERATE = 40  # enough to flag as possible, not enough to assert


def classify(confidence: Score, ev: Evidence, handle_is_official_ish: bool) -> Classification:
    signals = available_signals(ev)
    if not signals:
        # thin hydration — nothing was computable, so "we don't know" is the
        # honest answer, not a guess dressed up as unrelated.
        return Classification.UNKNOWN

    # A lone thumbnail match can never exceed possible_repost — pHash throws
    # occasional false positives and always needs a corroborating signal. The
    # same applies to a lone entity match: one shared proper noun is a
    # coincidence, and with no other signal present it renormalizes to 100.
    weak_alone = signals in ([EvidenceKind.THUMB_PHASH], [EvidenceKind.ENTITY_OVERLAP])

    if handle_is_official_ish and not weak_alone:
        # "Official" means the handle matches the YouTube channel's own handle
        # (or a user-confirmed account) — a verification badge alone is NOT
        # this signal; that check happens upstream, before this function.
        if confidence.value >= _MODERATE:
            return Classification.OFFICIAL
        return Classification.POSSIBLE_OFFICIAL

    if weak_alone:
        if confidence.value >= _MODERATE:
            return Classification.POSSIBLE_REPOST
        return Classification.UNRELATED

    if confidence.value >= _STRONG:
        return Classification.REPOST
    if confidence.value >= _MODERATE:
        return Classification.POSSIBLE_REPOST
    return Classification.UNRELATED
