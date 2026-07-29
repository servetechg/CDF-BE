"""LLM-generated search queries. See Docs/Plans/08.

The rule-based `query_builder.py` produces mechanically-correct but poor
queries: the whole title as an exact phrase (which essentially no repost
caption contains) and a bare channel handle (uselessly broad). A human
searching for a re-upload types something short and entity-led —
`ronaldo portugal croatia goal` — and that is what this module asks Gemini
for.

Returns the SAME `BuiltQuery` shape the rule-based builder returns, so
`pipeline/orchestrator.py` is indifferent to which path produced the queries;
they're persisted identically (with `query_source="llm"`, which makes
LLM-vs-rules yield directly comparable in SQL — see Docs/Plans/07's
per-query `searches` tracking).

**Returning `None` means "fall back to the rule-based battery".** That is a
normal, fully-supported outcome, not an error: no API key, kill-switch off,
quota exhausted, timeout, or a response we couldn't use.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict
from typing import Any

from app.config import settings
from app.discovery.query_builder import PLATFORM_DOMAINS, BuiltQuery
from app.infra import cache
from app.infra.gemini import generate_json
from app.infra.logging import get_logger

log = get_logger(__name__)

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "queries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "rationale": {"type": "string"},
                },
                "required": ["query", "rationale"],
            },
        }
    },
    "required": ["queries"],
}

_PROMPT = """You are helping find re-uploads of a YouTube video on {platform}.

Source video
  Title:       {title}
  Channel:     {channel}
  Description: {description}
  Tags:        {tags}
  Duration:    {duration}s

Write {n} DISTINCT search queries a real person would type into a search
engine to find {platform} posts of THIS video.

Rules:
- Short and natural: 3-8 words. NOT the full title.
- Lead with the specific entities (people, teams, places, song names,
  scorelines, event names) - those are what a re-uploader writes.
- Each query will be run against a web search engine and must return AT LEAST
  100 results, so prefer BROAD, high-recall phrasing over narrow exact
  phrasing - think "topic + entity", not a specific claim about the video.
- Vary the angle across the {n} queries: (1) main entity + event,
  (2) creator/channel name, (3) a distinctive moment or quote, (4) the
  sound/track or song title, (5) a topical hashtag-style phrase. Do not
  repeat the same head noun in all of them.
- Do NOT include "site:", quotes, or any search-engine operators.
- Do NOT include generic filler words like "video", "watch", "full".
Return JSON only."""

# Operators/punctuation the model is told not to emit but occasionally does
# anyway. Stripped defensively — WE build the dork, the model only supplies
# the terms (see Docs/Plans/08's "site: scoping is ours" constraint).
_OPERATOR_RE = re.compile(
    r"""\b(site|inurl|intitle|intext|filetype|before|after)\s*:\s*\S*""", re.IGNORECASE
)
_BOOLEAN_RE = re.compile(r"\b(AND|OR|NOT)\b")
_DESCRIPTION_CHARS = 600  # keep the prompt small; the first paragraphs carry the signal


def _sanitize(term: str) -> str:
    """Strip search operators, quotes, boolean keywords and leading `#` from
    a model-supplied term, leaving bare search words."""
    cleaned = _OPERATOR_RE.sub(" ", term or "")
    cleaned = _BOOLEAN_RE.sub(" ", cleaned)
    cleaned = cleaned.replace('"', " ").replace("'", " ")
    cleaned = re.sub(r"[()\[\]{}]", " ", cleaned)
    cleaned = re.sub(r"(?:^|\s)[#@]+", " ", cleaned)
    cleaned = re.sub(r"[-+~|]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _cache_key(info: dict[str, Any], platform: str) -> str:
    """Keyed on the source video id + platform + model + prompt revision, so
    re-running the same video reuses the queries (zero quota), while a model
    or prompt change correctly invalidates."""
    video_id = info.get("id") or info.get("webpage_url") or ""
    prompt_rev = hashlib.sha256(_PROMPT.encode()).hexdigest()[:8]
    # v2: bumped when the prompt shifted to broad/high-recall phrasing
    # (Docs/Plans/09) — a v1-cached narrow query would silently starve
    # pagination of results, so the version bump forces a clean regenerate.
    return f"llmq:v2:{settings.gemini_model}:{prompt_rev}:{platform}:{video_id}"


def _build_prompt(info: dict[str, Any], platform: str) -> str:
    description = (info.get("description") or "").strip()[:_DESCRIPTION_CHARS]
    tags = ", ".join(str(t) for t in (info.get("tags") or [])[:15])
    return _PROMPT.format(
        platform=platform,
        title=info.get("title") or "",
        channel=info.get("uploader") or info.get("channel") or "",
        description=description or "(none)",
        tags=tags or "(none)",
        duration=info.get("duration") or "?",
        n=settings.llm_queries_per_platform,
    )


def _to_built_queries(items: list[Any], platform: str) -> list[BuiltQuery]:
    """Sanitize + `site:`-wrap the model's raw terms. Deduped, capped."""
    domain_clause = " OR ".join(f"site:{d}" for d in PLATFORM_DOMAINS[platform])
    out: list[BuiltQuery] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        term = _sanitize(str(item.get("query", "")))
        if not term or term.lower() in seen:
            continue
        seen.add(term.lower())
        rank = len(out) + 1
        out.append(BuiltQuery(text=f"({domain_clause}) {term}", rank=rank, source="llm"))
        log.info(
            "llm.query.built",
            platform=platform,
            rank=rank,
            query=term,
            rationale=str(item.get("rationale", ""))[:200],
        )
        if len(out) >= settings.llm_queries_per_platform:
            break
    if len(out) < settings.llm_queries_per_platform:
        log.warning(
            "llm.query.short", platform=platform,
            got=len(out), want=settings.llm_queries_per_platform,
        )
    return out


async def generate_queries(info: dict[str, Any], platform: str) -> list[BuiltQuery] | None:
    """Gemini-generated queries for `platform`, or `None` to tell the caller
    to fall back to the rule-based battery.

    `info` is the yt-dlp info dict the orchestrator already holds — title,
    description, tags, duration — i.e. far more context than the oEmbed
    title+channel the rule-based path historically had.
    """
    if not settings.enable_llm_queries:
        return None
    if platform not in PLATFORM_DOMAINS:
        log.warning("llm.queries.fallback", platform=platform, reason="unknown platform")
        return None

    key = _cache_key(info, platform)
    cached = await cache.get_json(key)
    if cached and cached.get("queries"):
        try:
            queries = [BuiltQuery(**q) for q in cached["queries"]]
        except TypeError as exc:  # cache written by an older shape — treat as a miss
            log.warning("llm.queries.cache_corrupt", platform=platform, error=str(exc)[:200])
        else:
            log.info("llm.queries.cache_hit", platform=platform, n=len(queries))
            return queries

    data = await generate_json(_build_prompt(info, platform), _SCHEMA)
    if not data or not isinstance(data.get("queries"), list) or not data["queries"]:
        log.warning("llm.queries.fallback", platform=platform, reason="no usable response")
        return None

    out = _to_built_queries(data["queries"], platform)
    if not out:
        log.warning(
            "llm.queries.fallback", platform=platform, reason="all queries empty after sanitize"
        )
        return None

    await cache.set_json(
        key,
        {"queries": [asdict(q) for q in out]},
        ttl_seconds=settings.llm_query_cache_ttl_seconds,
    )
    return out
