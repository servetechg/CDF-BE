"""Build the per-platform search query battery. See §5.2.

Ranked most-precise-first; we stop as soon as we have good candidates because
search calls cost money and we have very few of them (§5.3). Never `#fyp` /
`#viral` — hashtags are ranked by IDF and only the rare ones are used.
"""

from __future__ import annotations

from app.discovery.source_signals import SourceSignals

MAX_QUERIES_PER_PLATFORM = 6  # ~18 searches per job across three platforms

PLATFORM_DOMAINS: dict[str, list[str]] = {
    "tiktok": ["tiktok.com"],
    "instagram": ["instagram.com/reel", "instagram.com/p", "instagram.com"],
    "facebook": ["facebook.com/watch", "facebook.com/reel", "facebook.com"],
}


def build_query_battery(sig: SourceSignals) -> dict[str, list[str]]:
    ranked = [
        f'"{sig.title_clean}" {sig.channel_name}',  # 1. exact title + who made it
        f'"{sig.distinctive_phrase}"',  # 2. the rarest phrase in the description
        *sig.handle_guesses[:2],  # 3. @handle variants
        f'"{sig.title_content_words}"',  # 4. title with stopwords removed
        *[f'"{c}"' for c in sig.noun_chunks],  # 5. noun-phrase chunks
        *sig.rare_hashtags[:2],  # 6. rarest hashtags — never #fyp
    ]
    return {
        platform: _dork(ranked, domains, cap=MAX_QUERIES_PER_PLATFORM)
        for platform, domains in PLATFORM_DOMAINS.items()
    }


def _dork(ranked_terms: list[str], domains: list[str], cap: int) -> list[str]:
    raise NotImplementedError
