"""Build the per-platform search query battery. See §5.2.

Ranked most-precise-first; we stop as soon as we have good candidates because
search calls cost money and we have very few of them (§5.3). "Never `#fyp` /
`#viral`" is an upstream guarantee: `compute_source_signals` (§4.5, still a
stub) is responsible for IDF-ranking hashtags so only rare ones ever land in
`SourceSignals.rare_hashtags` in the first place. This module has no hashtag-
frequency knowledge and just builds queries from whatever terms it's given.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.discovery.source_signals import SourceSignals
from app.infra.logging import get_logger

log = get_logger(__name__)

MAX_QUERIES_PER_PLATFORM = 6  # ~18 searches per job across three platforms

PLATFORM_DOMAINS: dict[str, list[str]] = {
    "tiktok": ["tiktok.com"],
    "instagram": ["instagram.com/reel", "instagram.com/p", "instagram.com"],
    "facebook": ["facebook.com/watch", "facebook.com/reel", "facebook.com"],
}


@dataclass
class BuiltQuery:
    """One query actually built, with enough context to persist it durably
    (`persistence/repo.py::create_search`) instead of only logging it —
    otherwise the query text and why it was built are lost the moment
    `query.built` scrolls off the terminal."""

    text: str
    rank: int  # position in the most-precise-first ranking, 1-based
    source: str  # which source signal produced it: title+channel|handle_guess|...


def build_query_battery(sig: SourceSignals) -> dict[str, list[BuiltQuery]]:
    # Each term is paired with a label naming which source signal produced it,
    # so `query.built`/`query.skipped_empty` logs — and the persisted
    # `searches` row — say exactly why a query exists, not just that it does.
    ranked: list[tuple[str, str]] = [
        (f'"{sig.title_clean}" {sig.channel_name}', "title+channel"),
        (f'"{sig.distinctive_phrase}"', "distinctive_phrase"),
        *((g, "handle_guess") for g in sig.handle_guesses[:2]),
        (f'"{sig.title_content_words}"', "title_only"),
        *((f'"{c}"', "noun_chunk") for c in sig.noun_chunks),
        *((h, "rare_hashtag") for h in sig.rare_hashtags[:2]),
    ]
    battery = {
        platform: _dork(ranked, domains, cap=MAX_QUERIES_PER_PLATFORM, platform=platform)
        for platform, domains in PLATFORM_DOMAINS.items()
    }
    for platform, queries in battery.items():
        log.info("query.battery.built", platform=platform, n_queries=len(queries))
    return battery


def _is_empty_term(term: str) -> bool:
    """Catches a bare empty string AND a quoted-empty placeholder like `""`
    (e.g. an unset `distinctive_phrase`) — both would build a query that's
    just `(site:...) ` or `(site:...) ""`, wasting a search on nothing."""
    return not term.strip().strip('"').strip()


def _dork(
    ranked_terms: list[tuple[str, str]], domains: list[str], cap: int, platform: str
) -> list[BuiltQuery]:
    domain_clause = " OR ".join(f"site:{d}" for d in domains)
    queries: list[BuiltQuery] = []
    seen: set[str] = set()
    for rank, (term, source) in enumerate(ranked_terms, start=1):
        term = term.strip()
        if _is_empty_term(term):
            log.info("query.skipped_empty", platform=platform, rank=rank, source=source)
            continue
        if term in seen:
            continue
        seen.add(term)
        query = f"({domain_clause}) {term}"
        log.info("query.built", platform=platform, rank=rank, source=source, query=query)
        queries.append(BuiltQuery(text=query, rank=rank, source=source))
        if len(queries) >= cap:
            break
    return queries
