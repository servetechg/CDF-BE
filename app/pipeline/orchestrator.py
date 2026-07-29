"""THE MAIN JOB, made real. See Docs/Plans/09-scale-discovery-and-persistence.md
(and Docs/Plans/07's original design) and `app/workers/tasks/analyze_url.py`.

Staged, batched, resumable — not one giant transaction:

    1. `_stage_source`   — pull the source video (yt-dlp) -> youtube_videos,
       create the analysis_runs row (the tracking id everything FKs to).
    2. `_stage_search`   — build the query battery (Gemini, falling back to
       the rule-based builder), run each query against SearXNG paginated to
       ~100 results, persist every hit verbatim -> searches/search_results.
       Skipped on `--resume` — that data is already durable.
    3. `_stage_discover` — filter to real platform-video URLs, dedupe, insert
       every surviving candidate (up to the cap) in ONE bulk statement
       -> candidate_videos, `pipeline_state="discovered"`.
    4. `_stage_hydrate`  — concurrent fan-out (bounded) over every discovered
       candidate: yt-dlp -> scraper -> oEmbed ladder, promoting the fields
       worth a real column (title/caption/author/sound/counts) plus the full
       `hydrated_metadata` JSONB, batch-committed.
    5. `_stage_download` — cheap-ranked download ORDER (no network — reads the
       hydrated columns), then concurrent (low, TikTok rate-limits hard)
       yt-dlp downloads for every hydrated candidate -> downloaded_videos.
    6. `_stage_score`    — corpus-derived hashtag IDF, then concurrent
       thumbnail fetch + pure evidence-building + scoring for every
       hydrated/downloaded candidate -> match_signals + folded scores.
    7. `_stage_finish`   — run -> succeeded/partial, log the full funnel.

Each stage reads its input from Postgres (`repo.candidates_in_state`), not an
in-memory list — that's what makes `--resume` free: re-entering a stage after
a crash just re-queries "what still owes this work".

Not a network-free module (unlike matching/scoring) — this is the one place
that ties network I/O (search, download, hydrate) to persistence (Postgres)
and computation (matching/scoring) into one job. `app/workers/tasks/
analyze_url.py` and `scripts/analyze_and_store.py` both call `run_analysis`;
`app/workers/tasks/score_candidates.py` re-uses `build_evidence`,
`build_opportunity_inputs`, `handle_is_official_ish`, `persist_evidence`, and
`_write_scores` from here for its network-free re-score. None of them
duplicate this logic.
"""

from __future__ import annotations

import math
import re
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import database_models as m
from app.config import settings
from app.discovery.candidate_ranker import rank_candidates
from app.discovery.dedupe import canonicalize_url
from app.discovery.llm_queries import generate_queries
from app.discovery.query_builder import BuiltQuery, build_query_battery
from app.discovery.serp.searxng import search as searxng_search
from app.discovery.source_signals import SourceSignals, build_source_signals
from app.discovery.source_signals import handle_guesses as compute_handle_guesses
from app.enums import EvidenceKind, PipelineState
from app.infra.http import get_client
from app.infra.logging import bind_run, get_logger
from app.matching.entities import entity_overlap
from app.matching.handle import jaro_winkler
from app.matching.hashtags import idf_weighted_jaccard
from app.matching.registry import Evidence, available_signals
from app.matching.sound import sound_match
from app.matching.temporal import duration_score, temporal_score
from app.matching.text import cosine_similarity
from app.matching.textnorm import extract_hashtags, normalize_for_match
from app.matching.thumbnail import min_hamming_distance, phash
from app.ml.embeddings import embed
from app.persistence import repo
from app.pipeline.batching import BatchResult, run_batched
from app.platforms.base import RawObservation
from app.platforms.tiktok import hydrate as hydrate_tiktok
from app.platforms.ytdlp import DownloadResult, download_to_storage, extract_info
from app.scoring.classify import classify
from app.scoring.confidence import SCORE_VERSION, Score, match_confidence
from app.scoring.opportunity import OpportunityInputs, opportunity_score

log = get_logger(__name__)

# One entry per platform this pipeline can search + discover candidates on.
# Only "tiktok" is wired to a hydrator today (Docs/Plans/09) — the shape is
# generic so adding a platform is config + a hydrator entry, not surgery.
_PLATFORM_VIDEO_RE = {
    "tiktok": re.compile(r"tiktok\.com/@[\w.-]+/video/\d+"),
    "instagram": re.compile(r"instagram\.com/(reel|p)/[\w-]+"),
    "facebook": re.compile(r"facebook\.com/(watch|reel)/"),
}
_HYDRATORS = {
    "tiktok": hydrate_tiktok,
}


# --------------------------------------------------------------------------
# Run context — carried through every stage
# --------------------------------------------------------------------------


@dataclass
class RunContext:
    run: m.AnalysisRun
    video: m.YoutubeVideo
    info: dict[str, Any]
    signals: SourceSignals
    source_thumb_hash: str | None
    platform: str = "tiktok"


def _source_info_from_row(video: m.YoutubeVideo) -> dict[str, Any]:
    """Adapts a persisted `YoutubeVideo` row back into the same shape
    `build_evidence`/query-building expect from a live yt-dlp info dict —
    used both by `score_candidates.py`'s network-free re-score and by
    `_stage_source` on `--resume` (Docs/Plans/09), where re-fetching the
    source video would be wasted quota."""
    tags = (video.tags or {}).get("tags")
    return {
        "id": video.platform_video_id,
        "title": video.title,
        "description": video.description,
        "uploader": video.channel_title,
        "uploader_id": video.channel_handle,
        "channel_id": video.channel_id,
        "tags": tags,
        "duration": video.duration_seconds,
        "timestamp": int(video.published_at.timestamp()) if video.published_at else None,
        "thumbnail": (video.thumbnails or {}).get("thumbnail"),
        "webpage_url": video.canonical_url,
    }


# --------------------------------------------------------------------------
# Stage 1 — source
# --------------------------------------------------------------------------


async def _stage_source(
    session: AsyncSession, youtube_url: str, resume_run_id: uuid.UUID | None
) -> RunContext:
    if resume_run_id is not None:
        run = await session.get(m.AnalysisRun, resume_run_id)
        if run is None:
            raise ValueError(f"no analysis_run {resume_run_id}")
        video = await session.get(m.YoutubeVideo, run.youtube_video_id)
        if video is None:
            raise ValueError(f"analysis_run {resume_run_id} has no source video")
        bind_run(f"run:{run.id.hex[:12]}")
        log.info("analysis.resume", run_id=str(run.id))
        info = _source_info_from_row(video)
        source_thumb_hash = await fetch_and_hash_thumbnail(info.get("thumbnail"))
        signals = SourceSignals(handle_guesses=compute_handle_guesses(video.channel_title or ""))
        return RunContext(
            run=run, video=video, info=info, signals=signals,
            source_thumb_hash=source_thumb_hash,
        )

    info = await extract_info(youtube_url)
    video = await repo.upsert_youtube_video(
        session,
        platform_video_id=info["id"],
        canonical_url=info.get("webpage_url", youtube_url),
        info=info,
    )
    run = await repo.create_analysis_run(session, youtube_video_id=video.id)
    bind_run(f"run:{run.id.hex[:12]}")
    log.info("analysis.start", run_id=str(run.id), url=youtube_url)

    source_thumb_hash = await fetch_and_hash_thumbnail(info.get("thumbnail"))
    # Built from the FULL yt-dlp info dict (description, tags, duration)
    # rather than oEmbed's title+channel — that's what populates
    # distinctive_phrase/noun_chunks/rare_hashtags and lifts the rule-based
    # query battery out of "whole title as an exact phrase" territory,
    # whether or not Gemini is available (Docs/Plans/08).
    signals = build_source_signals(info)
    return RunContext(
        run=run, video=video, info=info, signals=signals, source_thumb_hash=source_thumb_hash
    )


# --------------------------------------------------------------------------
# Stage 2 — search
# --------------------------------------------------------------------------


async def _queries_for(
    signals: SourceSignals, info: dict[str, Any], platform: str
) -> list[BuiltQuery]:
    """Gemini-generated queries when available, else the rule-based battery.

    The fallback is not an error path — it's the normal behaviour whenever
    Gemini is disabled, unkeyed, rate-limited, or unreachable (see
    Docs/Plans/08). `queries.source` in the logs always says which path ran.
    """
    llm = await generate_queries(info, platform)
    if llm:
        log.info("queries.source", platform=platform, source="llm", n=len(llm))
        return llm
    rule = build_query_battery(signals).get(platform, [])
    log.info("queries.source", platform=platform, source="rule_based", n=len(rule))
    return rule


async def _stage_search(session: AsyncSession, ctx: RunContext) -> None:
    """Runs the full query battery for `ctx.platform`, persisting ONE
    `searches` row PER INDIVIDUAL QUERY, each paginated against SearXNG to
    `settings.serp_results_per_query` (~100) results (Docs/Plans/09). Every
    hit is stored verbatim, including its `canonical_url`, so "how many real
    videos did this specific search lead to" is a plain SQL join, not a
    fuzzy string match. Each query's hits are committed before the next
    query runs, so a crash mid-battery loses nothing already found."""
    queries = await _queries_for(ctx.signals, ctx.info, ctx.platform)
    log.info(
        "search.stage.start", platform=ctx.platform, queries=len(queries),
        target_per_query=settings.serp_results_per_query,
    )
    for q in queries:
        search = await repo.create_search(
            session, run_id=ctx.run.id, platform=ctx.platform, provider="searxng",
            query=q.text, query_rank=q.rank, query_source=q.source,
        )
        results = await searxng_search(q.text, num=settings.serp_results_per_query)
        for r in results:
            await repo.add_search_result(
                session, search_id=search.id, platform=ctx.platform, result_url=r.url,
                canonical_url=canonicalize_url(r.url),
                payload={"title": r.title, "snippet": r.snippet, "page": r.page,
                        "rank": r.rank, "engine": r.engine},
            )
        await repo.set_search_state(
            session, search.id, "succeeded" if results else "empty", result_count=len(results)
        )
        await session.commit()
        log.info(
            "search.query.done", query=q.text, source=q.source, rank=q.rank,
            results=len(results),
        )


# --------------------------------------------------------------------------
# Stage 3 — discover: filter + dedupe every search_results row -> candidates
# --------------------------------------------------------------------------


async def _stage_discover(session: AsyncSession, ctx: RunContext) -> None:
    """Every SERP hit for this run -> deduped candidate rows, in first-seen
    order, each tagged with the search that found it first. Reads from
    `search_results` (already committed by `_stage_search`), not an
    in-memory list, so this stage is itself safely re-runnable."""
    # Ordered by (query_rank, in-query SERP page/rank), not created_at:
    # Postgres's now() is TRANSACTION-start time, and every hit from one
    # query is inserted in the same transaction (`_stage_search` commits once
    # per query, not once per hit) — so same-query rows share an identical
    # created_at and can't be told apart by it. The SERP page/rank recorded
    # on the payload (Docs/Plans/09) can.
    rows = (
        await session.execute(
            select(
                m.SearchResult.result_url, m.SearchResult.canonical_url, m.SearchResult.search_id,
                m.Search.query_rank, m.SearchResult.payload,
            )
            .join(m.Search, m.Search.id == m.SearchResult.search_id)
            .where(m.Search.analysis_run_id == ctx.run.id)
        )
    ).all()
    rows = sorted(
        rows,
        key=lambda r: (
            r.query_rank if r.query_rank is not None else 1_000_000,
            (r.payload or {}).get("page") or 0,
            (r.payload or {}).get("rank") or 0,
        ),
    )

    pattern = _PLATFORM_VIDEO_RE[ctx.platform]
    seen: set[str] = set()
    candidates: list[dict[str, Any]] = []
    for result_url, canonical, search_id, _query_rank, _payload in rows:
        url = canonical or result_url
        if not url or not pattern.search(url) or url in seen:
            continue
        seen.add(url)
        candidates.append(
            {"video_url": url, "discovered_rank": len(candidates) + 1, "search_id": search_id}
        )

    capped = candidates[: settings.candidate_download_max]
    inserted = await repo.bulk_insert_candidates(
        session, run_id=ctx.run.id, youtube_video_id=ctx.video.id,
        platform=ctx.platform, rows=capped,
    )
    log.info(
        "candidates.funnel", raw=len(rows), platform_matched=len(candidates),
        deduped=len(candidates), capped=len(capped), inserted=inserted,
        cap=settings.candidate_download_max,
    )


# --------------------------------------------------------------------------
# Evidence building — the computable-now signals (pure, no network)
# --------------------------------------------------------------------------


def _cosine(a: str | None, b: str | None) -> float | None:
    """MiniLM cosine over NORMALIZED text (Docs/Plans/08). Comparing raw
    strings meant emoji, #hashtags, @mentions and '(Official Video)'
    boilerplate all counted as signal — measured `title_cos` on a genuine
    match was 0.085."""
    left, right = normalize_for_match(a), normalize_for_match(b)
    if not left or not right:
        return None
    vectors = embed([left, right])
    return cosine_similarity(vectors[0], vectors[1])


def _best_cosine(pairs: list[tuple[str | None, str | None]]) -> float | None:
    """Max cosine across several candidate pairings. A YouTube title and a
    TikTok caption are different kinds of text, so a single fixed pairing is
    brittle — try title↔caption, title↔sound, content-words↔caption and keep
    the best evidence found."""
    scores = [s for s in (_cosine(a, b) for a, b in pairs) if s is not None]
    return max(scores) if scores else None


def _days_between(a: datetime | None, b: datetime | None) -> float | None:
    if a is None or b is None:
        return None
    return (a - b).total_seconds() / 86400


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


async def _fetch_bytes(url: str | None) -> bytes | None:
    """Best-effort image fetch — a thumbnail miss must never fail the whole
    candidate's scoring, it just means thumb_hamming stays None."""
    if not url:
        return None
    try:
        resp = await get_client().get(url, follow_redirects=True, timeout=10.0)
        resp.raise_for_status()
        return resp.content
    except Exception as exc:
        log.warning("evidence.thumbnail.fetch_fail", url=url, error=str(exc))
        return None


async def fetch_and_hash_thumbnail(url: str | None) -> str | None:
    """The only network-bound step of evidence-building, isolated so
    `build_evidence` itself can stay a pure function. Callers with network
    access (the live pipeline) call this first and pass the resulting hash
    in; callers restricted to already-persisted data (e.g. the network-free
    re-score) simply omit it — a missing thumb_hamming is a correctly-handled
    "not computed" signal, not a bug."""
    data = await _fetch_bytes(url)
    if not data:
        return None
    try:
        return phash(data)
    except Exception as exc:
        log.warning("evidence.thumbnail.hash_fail", url=url, error=str(exc))
        return None


def _best_handle_jw(guesses: list[str], candidate_handle: str | None) -> float | None:
    """Max Jaro-Winkler across every cross-platform handle guess. Comparing
    the candidate handle against the raw YouTube `uploader_id` directly is
    close to meaningless — a channel's YouTube handle and its TikTok handle
    are routinely different strings even for the SAME real account. Found
    live: without this, every genuine official TikTok post scored near-zero
    on handle_jw and a real official account was never once classified as
    `official`."""
    if not candidate_handle or not guesses:
        return None
    return max(jaro_winkler(g.lower(), candidate_handle.lower()) for g in guesses)


def build_hashtag_idf(captions: Sequence[str | None]) -> dict[str, float]:
    """Document frequency over THIS run's candidate captions (Docs/Plans/09)
    — replaces the previously-inert `idf={}` that made `idf_weighted_jaccard`
    degenerate to plain unweighted Jaccard (`#fyp` counting as much as a rare
    tag). `#fyp` appears in most of a run's captions and earns ~0 weight; a
    tag unique to the real clip earns ~log(N). Below a floor the sample is
    too small to be meaningful, so return `{}` and let
    `idf_weighted_jaccard` fall back to its `_DEFAULT_IDF` of 1.0."""
    docs = [c for c in captions if c]
    if len(docs) < 20:
        return {}
    df: Counter[str] = Counter()
    for caption in docs:
        for tag in extract_hashtags(caption):
            df[tag] += 1
    n = len(docs)
    return {tag: math.log(n / count) for tag, count in df.items() if count}


def build_evidence(
    source_info: dict[str, Any],
    obs: RawObservation,
    *,
    source_thumb_hash: str | None = None,
    candidate_thumb_hash: str | None = None,
    handle_guesses: list[str] | None = None,
    hashtag_idf: dict[str, float] | None = None,
) -> Evidence:
    """Pure — no network calls. Everything computable from the source's
    yt-dlp info + one candidate's hydrated `RawObservation`, plus optionally
    two pre-computed thumbnail pHashes (see `fetch_and_hash_thumbnail`),
    cross-platform handle guesses (see `_best_handle_jw`), and a run-corpus
    hashtag IDF table (see `build_hashtag_idf`). Every comparison is
    best-effort: a missing input just leaves that field `None`, which
    `matching.registry.available_signals` (and therefore scoring) correctly
    treats as "not computed", never as a zero."""
    source_title = source_info.get("title")
    source_channel = source_info.get("uploader") or source_info.get("channel")
    candidate_text = obs.title or obs.caption
    sound_name = (obs.payload or {}).get("sound") or None

    # Best-of several pairings rather than one brittle title↔caption compare.
    title_cosine = _best_cosine(
        [
            (source_title, candidate_text),
            (source_title, sound_name),
            (source_info.get("track") or source_title, obs.caption),
        ]
    )
    description_cosine = _cosine(source_info.get("description"), obs.caption)
    handle_jw = _best_handle_jw(handle_guesses or [], obs.handle)

    # The sound signal: token containment (pure), maxed with a MiniLM cosine
    # of the same pair so a paraphrased track name still registers.
    sound_token_score = sound_match(sound_name, source_title, source_channel)
    if sound_token_score is not None:
        sound_cos = _cosine(sound_name, source_title)
        sound_score = max(sound_token_score, sound_cos) if sound_cos is not None else (
            sound_token_score
        )
    else:
        sound_score = None

    entity_score = entity_overlap(
        f"{source_title or ''} {source_info.get('description') or ''}",
        f"{candidate_text or ''} {obs.caption or ''}",
    )

    source_tags = {t.lower() for t in (source_info.get("tags") or [])} | extract_hashtags(
        source_info.get("description")
    )
    candidate_tags = extract_hashtags(obs.caption)
    hashtag_jaccard = (
        idf_weighted_jaccard(source_tags, candidate_tags, idf=hashtag_idf or {})
        if source_tags and candidate_tags
        else None
    )

    dur_delta = (
        float(obs.duration_seconds - source_info["duration"])
        if obs.duration_seconds is not None and source_info.get("duration") is not None
        else None
    )

    source_published = None
    if source_info.get("timestamp"):
        source_published = datetime.fromtimestamp(int(source_info["timestamp"]), tz=UTC)
    date_delta = _days_between(_parse_iso(obs.published_at), source_published)

    thumb_hamming = None
    if candidate_thumb_hash and source_thumb_hash:
        thumb_hamming = min_hamming_distance(candidate_thumb_hash, {"source": source_thumb_hash})

    return Evidence(
        title_cosine=title_cosine,
        description_cosine=description_cosine,
        handle_jw=handle_jw,
        hashtag_jaccard=hashtag_jaccard,
        sound_match=sound_score,
        entity_overlap=entity_score,
        dur_delta=dur_delta,
        date_delta=date_delta,
        thumb_hamming=thumb_hamming,
        # media-pipeline slots (videohash/vpdq/tmk/audio_fp/ocr/transcript):
        # left None — next phase, once ffmpeg/fpcalc land (out of scope here).
    )


def _evidence_row(kind: EvidenceKind, ev: Evidence) -> tuple[dict[str, Any], float | None]:
    """(value JSONB, normalized strength) for one available signal, using the
    SAME normalization `scoring/confidence.py` uses — so an evidence_items row
    and the corresponding match_scores factor always agree."""
    if kind is EvidenceKind.TITLE_COS:
        return {"raw": ev.title_cosine}, ev.title_cosine
    if kind is EvidenceKind.DESCRIPTION_COS:
        return {"raw": ev.description_cosine}, ev.description_cosine
    if kind is EvidenceKind.HANDLE_JW:
        return {"raw": ev.handle_jw}, ev.handle_jw
    if kind is EvidenceKind.HASHTAG_JACCARD:
        return {"raw": ev.hashtag_jaccard}, ev.hashtag_jaccard
    if kind is EvidenceKind.SOUND_MATCH:
        return {"raw": ev.sound_match}, ev.sound_match
    if kind is EvidenceKind.ENTITY_OVERLAP:
        return {"raw": ev.entity_overlap}, ev.entity_overlap
    if kind is EvidenceKind.DURATION:
        assert ev.dur_delta is not None
        return {"raw_delta_seconds": ev.dur_delta}, duration_score(ev.dur_delta)
    if kind is EvidenceKind.RECENCY:
        assert ev.date_delta is not None
        return {"raw_delta_days": ev.date_delta}, temporal_score(ev.date_delta)
    if kind is EvidenceKind.THUMB_PHASH:
        assert ev.thumb_hamming is not None
        return {"raw_hamming": ev.thumb_hamming}, 1 - min(ev.thumb_hamming, 32) / 32
    raise AssertionError(f"no evidence-row mapping for {kind}: media-pipeline slot, not yet scored")


async def persist_evidence(
    session: AsyncSession, candidate_video_id: uuid.UUID, ev: Evidence
) -> None:
    for kind in available_signals(ev):
        value, strength = _evidence_row(kind, ev)
        await repo.add_match_signal(
            session, candidate_video_id=candidate_video_id, signal=kind.value,
            value=value, strength=strength,
        )


def handle_is_official_ish(guesses: list[str], candidate_handle: str | None) -> bool:
    """"Official" means the candidate's handle matches one of the channel's
    cross-platform handle guesses (`discovery/source_signals.handle_guesses`)
    — not a verification badge, not a vibe, and not a direct string compare
    against the raw YouTube handle (a channel's YouTube and TikTok handles
    are routinely different strings for the same real account). Exact match
    against any guess, or a very high Jaro-Winkler score against the closest
    one (typo/casing-level variance beyond what the guess list already
    covers)."""
    if not candidate_handle or not guesses:
        return False
    candidate = candidate_handle.strip().lower().lstrip("@")
    normalized = [g.strip().lower().lstrip("@") for g in guesses]
    if candidate in normalized:
        return True
    return max(jaro_winkler(g, candidate) for g in normalized) >= 0.92


def build_opportunity_inputs(obs: RawObservation, is_official: bool) -> OpportunityInputs:
    payload = obs.payload or {}
    stats = payload.get("stats") or {}
    views = payload.get("view_count") or stats.get("play_count") or 0
    likes = payload.get("like_count") or stats.get("like_count") or 0
    comments = payload.get("comment_count") or stats.get("comment_count") or 0
    shares = payload.get("repost_count") or stats.get("share_count") or 0
    published = _parse_iso(obs.published_at)
    days_since = (datetime.now(UTC) - published).days if published else 365
    return OpportunityInputs(
        distribution_gap=not is_official,
        repost_views=int(views or 0),
        repost_likes=int(likes or 0),
        repost_comments=int(comments or 0),
        repost_shares=int(shares or 0),
        contactable=bool(obs.handle),
        days_since_repost=max(days_since, 0),
        platform_priority=1.0,
    )


def _retain_until() -> datetime:
    return datetime.now(UTC) + timedelta(days=settings.media_retention_days)


async def _write_scores(
    session: AsyncSession, candidate_video_id: uuid.UUID, handle_guesses: list[str],
    obs: RawObservation, ev: Evidence,
) -> tuple[Score, str]:
    """Confidence -> classification -> opportunity -> one folded write. Shared
    by `_stage_score` (the live pipeline) and `score_candidates.py` (the
    network-free re-score task) so the scoring sequence lives in exactly one
    place."""
    score: Score = match_confidence(ev)
    is_official = handle_is_official_ish(handle_guesses, obs.handle)
    cls = classify(score, ev, is_official)
    opp_inputs = build_opportunity_inputs(obs, is_official)
    opp_value = opportunity_score(opp_inputs)

    await repo.set_scores(
        session, candidate_video_id,
        classification=cls.value,
        classification_reason={
            "signals": [k.value for k in available_signals(ev)],
            "handle_is_official": is_official,
        },
        confidence=score.value,
        confidence_factors=[list(f) for f in score.factors],
        opportunity=opp_value,
        opportunity_factors=[
            {"name": "distribution_gap", "value": opp_inputs.distribution_gap},
            {"name": "repost_views", "value": opp_inputs.repost_views},
            {"name": "repost_likes", "value": opp_inputs.repost_likes},
            {"name": "repost_comments", "value": opp_inputs.repost_comments},
            {"name": "repost_shares", "value": opp_inputs.repost_shares},
            {"name": "contactable", "value": opp_inputs.contactable},
            {"name": "days_since_repost", "value": opp_inputs.days_since_repost},
        ],
        score_version=score.score_version,
    )
    return score, cls.value


# --------------------------------------------------------------------------
# Stage 4 — hydrate
# --------------------------------------------------------------------------


def _details_from_obs(obs: RawObservation) -> dict[str, Any]:
    """Promotes the fields worth having as real columns (Docs/Plans/09).
    Handles both the yt-dlp payload shape (flat view_count/like_count) and
    the scraper's nested `payload["stats"]` shape — whichever rung won for
    this candidate."""
    p = obs.payload or {}
    stats = p.get("stats") or {}
    return {
        "title": obs.title,
        "caption": obs.caption,
        "author_name": p.get("author_name") or p.get("uploader"),
        "sound_name": p.get("sound") or p.get("track"),
        "duration_seconds": obs.duration_seconds,
        "published_at": _parse_iso(obs.published_at),
        "thumbnail_url": obs.thumbnail_url,
        "view_count": p.get("view_count") or stats.get("play_count"),
        "like_count": p.get("like_count") or stats.get("like_count"),
        "comment_count": p.get("comment_count") or stats.get("comment_count"),
        "share_count": p.get("repost_count") or stats.get("share_count"),
    }


def _with_video_url(candidates: list[m.CandidateVideo]) -> list[m.CandidateVideo]:
    """`video_url` is nullable in the schema (a historical artifact), but
    every row this pipeline inserts always has one — a NULL here means
    corrupt data, not a valid state to hydrate/download/rank against."""
    return [c for c in candidates if c.video_url is not None]


def _urls(candidates: list[m.CandidateVideo]) -> list[str]:
    """`list[str]`, not `list[str | None]` — call after `_with_video_url` so
    the assertion never actually fires; it exists so callers passing this
    into `run_batched`/`rank_candidates` don't have to juggle `str | None`
    for a column that is never actually null on this path."""
    urls: list[str] = []
    for c in candidates:
        assert c.video_url is not None
        urls.append(c.video_url)
    return urls


async def _stage_hydrate(session: AsyncSession, ctx: RunContext) -> None:
    pending = _with_video_url(
        await repo.candidates_in_state(session, ctx.run.id, PipelineState.DISCOVERED.value)
    )
    if not pending:
        return
    log.info(
        "hydrate.stage.start", run_id=str(ctx.run.id), n=len(pending),
        concurrency=settings.candidate_hydrate_concurrency,
    )
    id_by_url = {c.video_url: c.id for c in pending}
    hydrate = _HYDRATORS[ctx.platform]

    async def on_batch(results: list[BatchResult]) -> None:
        for url, obs, err in results:
            cid = id_by_url[url]
            try:
                async with session.begin_nested():
                    # A SAVEPOINT, not just a try/except: once any statement
                    # in this session fails to flush, SQLAlchemy marks the
                    # WHOLE session "pending rollback" and refuses every
                    # further statement — found live in Plan 07, where one
                    # candidate's JSON-serialization failure silently killed
                    # every candidate after it in the same batch.
                    if err or obs is None:
                        await repo.set_candidate_state(
                            session, cid, PipelineState.HYDRATE_FAILED.value,
                            error={"stage": "hydrate", "message": err},
                        )
                        continue
                    payload = obs.payload or {}
                    await repo.set_candidate_hydration(
                        session, cid,
                        handle=obs.handle,
                        hydration_source=payload.get("hydration_source"),
                        hydration_thin=payload.get("evidence_hints") == "thin",
                        hydrated_metadata=asdict(obs),
                        details=_details_from_obs(obs),
                        state=PipelineState.HYDRATED.value,
                    )
            except Exception as exc:
                log.error("hydrate.persist.fail", url=url, error=str(exc))
        await session.commit()

    await run_batched(
        _urls(pending), hydrate, on_batch,
        concurrency=settings.candidate_hydrate_concurrency,
        batch_size=settings.candidate_batch_size,
        label="hydrate", retries=settings.candidate_max_retries,
    )


# --------------------------------------------------------------------------
# Stage 5 — download
# --------------------------------------------------------------------------


async def _stage_download(session: AsyncSession, ctx: RunContext) -> None:
    """Downloads every hydrated candidate (owner decision: download-all, not
    top-N — Docs/Plans/09). The cheap pre-ranker still earns its keep here as
    a download ORDER, not a filter: if a run is interrupted partway through,
    the most promising candidates are the ones already on disk. Network-free
    — `look` is read straight off the columns `_stage_hydrate` just wrote,
    not re-fetched via `quick_look`."""
    pending = _with_video_url(
        await repo.candidates_in_state(session, ctx.run.id, PipelineState.HYDRATED.value)
    )
    if not pending:
        return

    looks: list[tuple[str, dict[str, str]]] = [
        (
            url,
            {
                "handle": c.handle or "", "caption": c.caption or "",
                "author_name": c.author_name or "", "sound": c.sound_name or "",
            },
        )
        for url, c in zip(_urls(pending), pending, strict=True)
    ]
    order = {r.url: i for i, r in enumerate(rank_candidates(ctx.signals, looks))}
    pending.sort(key=lambda c: order.get(c.video_url or "", len(order)))

    log.info(
        "download.stage.start", run_id=str(ctx.run.id), n=len(pending),
        concurrency=settings.candidate_download_concurrency, fmt=settings.candidate_download_format,
    )
    id_by_url = {c.video_url: c.id for c in pending}
    prefix = f"{settings.candidate_storage_prefix}/{ctx.run.id.hex}"

    async def work(url: str) -> DownloadResult:
        return await download_to_storage(url, prefix=prefix, fmt=settings.candidate_download_format)

    async def on_batch(results: list[BatchResult]) -> None:
        for url, dl, err in results:
            cid = id_by_url[url]
            try:
                async with session.begin_nested():
                    if err or dl is None:
                        # A failed download must NOT block scoring — metadata
                        # scoring works fine without the bytes.
                        await repo.set_candidate_state(
                            session, cid, PipelineState.DOWNLOAD_FAILED.value,
                            error={"stage": "download", "message": err},
                        )
                        continue
                    await repo.create_downloaded_video(
                        session, candidate_video_id=cid, storage_key=dl.storage_key,
                        content_sha256=dl.content_sha256, size_bytes=dl.size_bytes,
                        source_url=url, retain_until=_retain_until(),
                    )
                    await repo.set_candidate_state(session, cid, PipelineState.DOWNLOADED.value)
            except Exception as exc:
                log.error("download.persist.fail", url=url, error=str(exc))
        await session.commit()

    await run_batched(
        _urls(pending), work, on_batch,
        concurrency=settings.candidate_download_concurrency,
        batch_size=settings.candidate_batch_size,
        label="download", retries=settings.candidate_max_retries,
    )


# --------------------------------------------------------------------------
# Stage 6 — score
# --------------------------------------------------------------------------


async def _stage_score(session: AsyncSession, ctx: RunContext) -> None:
    pending = await repo.candidates_in_state(
        session, ctx.run.id,
        PipelineState.HYDRATED.value, PipelineState.DOWNLOADED.value,
        PipelineState.DOWNLOAD_FAILED.value,
    )
    if not pending:
        return

    idf = build_hashtag_idf([c.caption for c in pending])
    log.info(
        "score.idf.built", corpus=len([c for c in pending if c.caption]), terms=len(idf),
        most_common=sorted(idf, key=lambda tag: idf[tag])[:5] if idf else [],
    )
    log.info(
        "score.stage.start", run_id=str(ctx.run.id), n=len(pending), idf_terms=len(idf),
        score_version=SCORE_VERSION,
    )
    by_id = {c.id: c for c in pending}

    async def work(cid: uuid.UUID) -> str | None:
        return await fetch_and_hash_thumbnail(by_id[cid].thumbnail_url)

    async def on_batch(results: list[BatchResult]) -> None:
        for cid, thumb_hash, _err in results:
            cand = by_id[cid]
            try:
                async with session.begin_nested():
                    # Every candidate reaching this stage went through
                    # `_stage_hydrate`, which always sets `hydrated_metadata`
                    # before advancing past `discovered` — a None here is
                    # corrupt data, not a valid "not yet hydrated" state (that
                    # candidate wouldn't be in `pending` at all).
                    assert cand.hydrated_metadata is not None
                    obs = RawObservation(**cand.hydrated_metadata)
                    ev = build_evidence(
                        ctx.info, obs,
                        source_thumb_hash=ctx.source_thumb_hash,
                        candidate_thumb_hash=thumb_hash,  # None on fetch failure: fine
                        handle_guesses=ctx.signals.handle_guesses,
                        hashtag_idf=idf,
                    )
                    await persist_evidence(session, cid, ev)
                    score, cls_value = await _write_scores(
                        session, cid, ctx.signals.handle_guesses, obs, ev
                    )
                    await repo.set_candidate_state(session, cid, PipelineState.SCORED.value)
                    log.info(
                        "candidate.scored.db", candidate_video_id=str(cid),
                        confidence=score.value, classification=cls_value,
                    )
            except Exception as exc:
                log.error("score.persist.fail", candidate_id=str(cid), error=str(exc))
                await repo.set_candidate_state(
                    session, cid, PipelineState.SCORE_FAILED.value,
                    error={"stage": "score", "message": str(exc)[:500]},
                )
        await session.commit()

    await run_batched(
        list(by_id), work, on_batch,
        concurrency=settings.candidate_score_concurrency,
        batch_size=settings.candidate_batch_size,
        label="score",
    )


# --------------------------------------------------------------------------
# Stage 7 — finish
# --------------------------------------------------------------------------


async def _stage_finish(session: AsyncSession, ctx: RunContext) -> uuid.UUID:
    summary = await repo.run_summary(session, ctx.run.id)
    had_failures = any(
        key.startswith("state_") and key.endswith("_failed") and count
        for key, count in summary.items()
    )
    await repo.set_run_status(session, ctx.run.id, "partial" if had_failures else "succeeded")
    await session.commit()
    log.info("analysis.done", run_id=str(ctx.run.id), **summary)
    return ctx.run.id


# --------------------------------------------------------------------------
# The orchestrator
# --------------------------------------------------------------------------


async def run_analysis(
    session: AsyncSession,
    *,
    youtube_url: str,
    download_candidates: bool = True,
    resume_run_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """Runs the full pipeline for one YouTube source video, or resumes an
    existing `analysis_runs` row (`resume_run_id`) picking up whatever
    stage(s) it hadn't finished — search/discover are skipped on resume since
    that data is already durable; hydrate/download/score each re-query "what
    still owes this work" from Postgres, so a partially-completed stage
    finishes the remainder rather than redoing completed items."""
    ctx = await _stage_source(session, youtube_url, resume_run_id)
    await session.commit()  # the run row exists from here on, even if we crash next

    if resume_run_id is None:
        await _stage_search(session, ctx)
        await _stage_discover(session, ctx)
        await session.commit()

    await _stage_hydrate(session, ctx)
    if download_candidates and settings.enable_candidate_download:
        await _stage_download(session, ctx)
    await _stage_score(session, ctx)
    return await _stage_finish(session, ctx)
