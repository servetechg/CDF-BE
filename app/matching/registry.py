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
    description_cosine: float | None = None
    handle_jw: float | None = None
    hashtag_jaccard: float | None = None
    # Docs/Plans/08. `sound_match` is the strongest cheap repost signal —
    # TikTok's attached track name vs the source title; it was fetched by
    # `quick_look()` and discarded before this. `entity_overlap` compares the
    # identifying proper nouns rather than whole strings.
    sound_match: float | None = None
    entity_overlap: float | None = None
    dur_delta: float | None = None
    date_delta: float | None = None
    thumb_hamming: int | None = None
    videohash_hamming: int | None = None
    vpdq_match: float | None = None
    tmk_cosine: float | None = None
    audio_fp_match: bool | None = None
    ocr_match: float | None = None
    transcript_cosine: float | None = None


# Field name -> the EvidenceKind it corresponds to, in dataclass field order.
_FIELD_TO_KIND: dict[str, EvidenceKind] = {
    "title_cosine": EvidenceKind.TITLE_COS,
    "description_cosine": EvidenceKind.DESCRIPTION_COS,
    "handle_jw": EvidenceKind.HANDLE_JW,
    "hashtag_jaccard": EvidenceKind.HASHTAG_JACCARD,
    "sound_match": EvidenceKind.SOUND_MATCH,
    "entity_overlap": EvidenceKind.ENTITY_OVERLAP,
    "dur_delta": EvidenceKind.DURATION,
    "date_delta": EvidenceKind.RECENCY,
    "thumb_hamming": EvidenceKind.THUMB_PHASH,
    "videohash_hamming": EvidenceKind.VIDEOHASH,
    "vpdq_match": EvidenceKind.VPDQ,
    "tmk_cosine": EvidenceKind.TMK_PDQF,
    "audio_fp_match": EvidenceKind.AUDIO_FP,
    "ocr_match": EvidenceKind.OCR_TEXT,
    "transcript_cosine": EvidenceKind.TRANSCRIPT,
}


def available_signals(ev: Evidence) -> list[EvidenceKind]:
    """Returns the subset of `EvidenceKind` this evidence can score — exactly
    the fields that aren't `None`."""
    return [
        kind for field, kind in _FIELD_TO_KIND.items() if getattr(ev, field) is not None
    ]
