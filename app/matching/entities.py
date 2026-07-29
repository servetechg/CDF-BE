"""Entity/keyword overlap — a matching signal. See Docs/Plans/08.

For a clip titled "Cristiano Ronaldo Goal | Portugal 2-1 Croatia", the tokens
that actually identify it are `ronaldo` / `portugal` / `croatia` / `2-1`. A
whole-string cosine between a long YouTube title and a five-word TikTok
caption washes those out; intersecting the proper nouns does not.

Pure and network-free (§3 rule 2).
"""

from __future__ import annotations

from app.matching.textnorm import extract_entities


def entity_overlap(source_text: str | None, candidate_text: str | None) -> float | None:
    """0-1 containment of the source's identifying entities in the candidate's
    (or vice-versa), or `None` when either side has no entities to compare —
    "not computed", never a fake zero.

    Uses **containment** (`|A∩B| / min(|A|,|B|)`) rather than Jaccard on
    purpose: a TikTok caption is far shorter than a YouTube title+description,
    so plain Jaccard would punish a genuine match simply for being terse.

    A single shared entity only earns half credit — one common proper noun
    ("Portugal") is weak evidence on its own. `scoring/classify.py` applies a
    further guardrail so a lone entity match can never be called a repost.
    """
    source = extract_entities(source_text)
    candidate = extract_entities(candidate_text)
    if not source or not candidate:
        return None

    shared = source & candidate
    if not shared:
        return 0.0

    containment = len(shared) / min(len(source), len(candidate))
    damping = min(1.0, len(shared) / 2.0)
    return round(min(1.0, containment * damping), 6)
