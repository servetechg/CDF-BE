"""Which comparisons are POSSIBLE with the data we have. See §6.

A candidate that only came back from oEmbed gets signals 1-5 (text, handle,
hashtags, temporal, thumbnail). A candidate that went through the media
pipeline gets all ten. This module never touches the network (§3, rule 2) —
it only inspects what evidence already exists for a candidate.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.enums import EvidenceKind


@dataclass
class Evidence:
    """Everything gathered for one candidate that scoring might use.
    Fields are `None` when that signal couldn't be computed — never zero."""

    title_cosine: float | None = None
    handle_jw: float | None = None
    hashtag_jaccard: float | None = None
    dur_delta: float | None = None
    date_delta: float | None = None
    thumb_hamming: int | None = None
    videohash_hamming: int | None = None
    vpdq_match: float | None = None
    tmk_cosine: float | None = None
    audio_fp_match: bool | None = None
    ocr_match: float | None = None
    transcript_cosine: float | None = None


def available_signals(ev: Evidence) -> list[EvidenceKind]:
    """Returns the subset of `EvidenceKind` this evidence can score."""
    raise NotImplementedError
