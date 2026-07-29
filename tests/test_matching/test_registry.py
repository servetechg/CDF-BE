"""Docs/Plans/07-db-persistence-and-scoring.md — available_signals()."""

from __future__ import annotations

from app.enums import EvidenceKind
from app.matching.registry import Evidence, available_signals


def test_no_evidence_yields_no_signals() -> None:
    assert available_signals(Evidence()) == []


def test_only_non_none_fields_are_reported() -> None:
    ev = Evidence(title_cosine=0.9, handle_jw=0.5)
    kinds = available_signals(ev)
    assert set(kinds) == {EvidenceKind.TITLE_COS, EvidenceKind.HANDLE_JW}


def test_description_cosine_maps_to_its_own_kind() -> None:
    ev = Evidence(description_cosine=0.4)
    assert available_signals(ev) == [EvidenceKind.DESCRIPTION_COS]


def test_zero_is_not_treated_as_missing() -> None:
    """A real zero score is still a computed signal — only None means missing."""
    ev = Evidence(hashtag_jaccard=0.0)
    assert available_signals(ev) == [EvidenceKind.HASHTAG_JACCARD]
