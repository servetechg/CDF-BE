# Plan 07 — Postgres persistence + download-all + scoring wiring (the foundational data pipeline)

**Status:** 🟢 Done · **Belongs to:** Phase 3 (persistence + scoring) · cross-cuts every module

## Completion notes

### Search tracking (follow-up, same plan)

Owner feedback: search queries that repeat/vary need to be properly stored
and traced through to how much they actually found. Two gaps closed:

- **`searches` is now one row per individual query, not one per platform per
  run.** `discovery/query_builder.py::build_query_battery` already ranked
  several query variants per platform (title+channel, handle guess, title
  only, ...) but only logged the text — never persisted it. Added a
  `BuiltQuery` dataclass (`text`, `rank`, `source`) as the return type, and
  `searches` gained `query`/`query_rank`/`query_source` columns. `_search_tiktok`
  in the orchestrator now creates one `Search` row per query with its own
  `state`/`result_count`, instead of one aggregate row for the whole battery.
- **`search_results.canonical_url`** — computed with the same
  `dedupe.canonicalize_url` normalization used for `candidate_videos.video_url`
  — makes "how many real videos did this specific search lead to" a plain SQL
  join (`search_results.canonical_url = candidate_videos.video_url`) instead
  of a fuzzy string match or a log-reconstruction exercise.
- Rebuilt the schema fresh again (same disposable-dev-data rationale as the
  first clean-up); `tests/test_persistence/test_repo.py` extended with real
  assertions on `query`/`query_rank`/`query_source` and the canonical-url join.
- Live-verified: a real run showed 4 persisted queries (ranks 1/3/4/5 — rank 2
  was `distinctive_phrase`, correctly skipped as empty), each with its real
  hit count, and the join correctly showed exactly how many of each query's
  hits became actual candidates (e.g. rank 1: 5 raw hits → 2 became
  candidates). 129 total tests green.

### Schema clean-up (follow-up, same plan)

After the first cut landed, a pgAdmin walk-through showed the DB was hard to
read: ~7 mostly-empty scaffolding tables, cryptic names, and scores split
across `match_scores`/`opportunity_scores`/`evidence_items` so you couldn't
tell which video scored what without a 3-way join. Restructured to a clean
**7-table** schema (owner decision, full clean-up):

- **Renames** → self-explanatory: `source_videos`→`youtube_videos`,
  `analysis_jobs`→`analysis_runs`, `provider_runs`→`searches`,
  `raw_observations`→`search_results`, `candidates`→`candidate_videos`,
  `media_assets`→`downloaded_videos`, `evidence_items`→`match_signals`.
- **Folded scores**: `confidence`/`opportunity` (+ `*_factors`) now live on
  `candidate_videos` — opening that one table shows URL + handle + verdict +
  both scores, no joins. `repo.set_scores()` replaces the three separate
  score/classification writes.
- **Dropped** (deferred to their phase): `users`, `projects`, `audit_events`,
  `leads`, `outreach_drafts`, `audio_fingerprints`, and the deep-media columns
  on the downloaded-videos table.
- Collapsed the two migrations into one fresh `initial clean schema` migration
  (dev data is reproducible); design doc §12 rewritten to match.
- API-layer stubs (`routers/*`, `models.py` DTOs, all enums) left untouched —
  they don't query the ORM, so dropping tables didn't break app import.
- Re-verified live end to end: clean run wrote 1 run, 5 candidate_videos (each
  with folded confidence/opportunity), 5 downloaded_videos (byte-verified
  MP4s), 34 match_signals; 121 default + 7 integration/network tests green.

### Original implementation

Implemented as specced, plus three real bugs found and fixed via live
verification (not hypothetical — each one produced visibly wrong output
before the fix):

1. **SQLAlchemy identity-map staleness on upsert.** `upsert_source_video`/
   `upsert_candidate`'s `INSERT ... ON CONFLICT DO UPDATE ... RETURNING`
   silently returned the FIRST call's cached in-memory object on a second
   call within the same session, not the just-updated row — caught by the
   persistence integration test, not by inspection. Fixed with
   `.execution_options(populate_existing=True)` on both statements.
2. **`numpy.int64` isn't JSON-serializable.** `imagehash`'s hash subtraction
   (`ImageHash.__sub__`) returns `numpy.int64`, not a native `int`. Left
   un-cast, `thumb_hamming` broke JSONB serialization the moment any
   candidate's evidence was persisted — every single candidate in the first
   live run failed. Fixed by casting in `matching/thumbnail.py::
   min_hamming_distance`. A second, compounding bug this exposed: one
   candidate's flush failure was poisoning the whole job's SQLAlchemy
   session ("PendingRollbackError"), silently failing every candidate after
   it — fixed by wrapping each candidate's processing in `session.
   begin_nested()` (a SAVEPOINT), in both `run_analysis` and
   `score_candidates`, so one bad candidate can no longer take the rest of
   the job down with it.
3. **yt-dlp's `uploader`/`uploader_id` fields are reversed between
   platforms.** Verified live by inspecting real yt-dlp output for both
   platforms: TikTok's `uploader` is the readable @handle
   ("rickastleyofficial"), `uploader_id` is an opaque numeric account id;
   YouTube's mapping is the exact opposite. `hydration/ytdlp.py::dump_json`
   picked `uploader_id` first unconditionally — meaning every TikTok
   candidate's stored "handle" was actually a meaningless numeric string.
   This silently broke handle-based matching end to end: before the fix,
   every genuine `@rickastleyofficial` post scored as a handle mismatch and
   classified `unrelated`; after the fix (a platform-aware
   `_pick_handle()`), the same posts correctly show `handle_jw=1.0` and
   classify `possible_official`.

**Live-verified end to end**: a real run against a YouTube URL produced one
`analysis_jobs` row, 5 `candidates` rows, 5 `media_assets` rows (each with a
real `storage_key` + `content_sha256`, byte-verified as genuine MP4s in
MinIO, hash matching the stored bytes), a full `evidence_items` breakdown per
candidate, and `match_scores` ranking real official posts by actual computed
confidence. `source_videos` upsert confirmed idempotent across 4 repeated
runs of the same URL (still exactly 1 row). All 121 tests pass (up from 78 at
the start of this plan), ruff/mypy clean (2 pre-existing, unrelated errors).

## Context

Today the whole pipeline runs as a standalone script (`scripts/search_and_hydrate.py`)
that prints JSON and **persists nothing** — every run's work is thrown away.
The database schema already exists and is comprehensive (`app/database_models.py`:
`source_videos`, `analysis_jobs`, `provider_runs`, `raw_observations`,
`candidates`, `media_assets`, `evidence_items`, `match_scores`,
`opportunity_scores`, …) but **no code writes to it**.

This plan (a) makes every module's output land in Postgres cleanly and
trackably, (b) reverses the flow to **download every scraped candidate first,
then analyze, then rank** (deep ML later needs the file on disk, so we must
download before we can score), (c) threads a **unique tracking ID** through
everything (the `analysis_jobs.id` UUID as the process key + a per-file
`content_sha256` content hash), and (d) computes an **overall confidence as a
weighted sum of separate sub-scores** (title, handle, duration, recency,
thumbnail now — audio/video/tmk as ready slots for the next phase).

**Owner decisions locked (this session):**
1. **Foundational focus** — build the DB + pipeline architecture and the *easy*
   matching now (title, description, hashtags, handle, duration, recency,
   thumbnail image). Deep audio/frame ML is a later phase; wire it as slots.
2. **Download all**, but **controllable via env/settings** (a job that finds
   200 candidates must be bounded) — because without the downloaded file, deep
   ML later can't run.
3. **Keep the existing 8-signal confidence design** (`scoring/confidence.py` +
   `weights.py`) — do NOT restructure into new buckets. Feed it the signals
   computable now; missing signals renormalize away (already coded).

## Architecture overview

```
YouTube URL
  │
  ▼  extract_info (yt-dlp)                     ┌─────────────────────────────┐
source_videos ◄───────────────────────────────┤ analysis_jobs (id = PROCESS  │
  │  (+ optional source file → media_assets)   │  TRACKING ID; logging run_id │
  ▼                                            │  = job:<hex12>)              │
build SourceSignals ─► query_builder           └─────────────────────────────┘
  │
  ▼  search (searxng)         ─► provider_runs (state machine) ─► raw_observations (verbatim)
candidate URLs (regex+dedupe) ─► candidates  (ALL of them, classification='unknown')
  │
  ▼  DOWNLOAD ALL (capped, env-gated)          each file: sha256 + size + storage_key
media_assets  (storage_key = candidates/{job}/{id}-{sha8}.mp4, content_sha256, status)
  │
  ▼  ANALYZE each downloaded candidate  ─► Evidence(title_cos, handle_jw, dur, recency,
  │        (matching/ + ml/embeddings)          thumb_phash [+ description/hashtag recorded])
  │                                       ─► evidence_items  (one row per sub-score)
  ▼  SCORE  match_confidence(Evidence)    ─► match_scores (value 0-100 + factors + version)
  │         classify(...)                 ─► candidates.classification / reason
  │         opportunity(...)              ─► opportunity_scores
  ▼  RANK candidates by match_scores.value  (the NEW ranking — replaces the pre-download
                                             cheap ranker; that ranker now only decides
                                             WHICH to download when count > cap)
job → succeeded | partial
```

**Two tracking IDs, by design:**
- `analysis_jobs.id` (UUID) = the **process/run key**. Every row FKs back to it;
  logging binds `run_id = job:<id.hex[:12]>` so one job's whole journey greps out.
- `media_assets.content_sha256` = the **content key**. SHA-256 of the downloaded
  bytes → dedups identical videos across candidates/jobs and is the durable
  handle for later ML artifacts.

## Reuse (do not reinvent)
- `app/db.py::get_session` (async session ctx mgr), `Base`, `engine`.
- `app/database_models.py` — all ORM models already exist; only a small delta (Step 1).
- `app/platforms/ytdlp.py::download_to_storage` — extend for sha256 + durable key.
- `app/scraping/download.py::upload_file_to_storage` — the boto3 uploader.
- `app/scoring/confidence.py::match_confidence` — the weighted renormalizing sum (done).
- `app/scoring/weights.py` — v2.0 weights (done).
- `app/matching/registry.py::Evidence` — the per-candidate evidence dataclass (done).
- `app/ml/embeddings.py` — MiniLM (implement `embed()`; deps present).
- `app/discovery/candidate_ranker.py` — reused only to pick which to download when over cap.
- `imagehash` + `PIL` + `sentence-transformers` are installed.

---

## Step 0 — Save the plan
This file is `Docs/Plans/07-db-persistence-and-scoring.md`; add its row to
`Docs/Plans/README.md` (🔵 Planned).

## Step 1 — Schema delta + Alembic migration
Two small changes; everything else already exists.

1. **`media_assets`** — add columns to record the downloaded file (no existing
   place stores the object path!):
   ```python
   storage_key:     Mapped[str | None]  = mapped_column(Text)        # MinIO object key
   content_sha256:  Mapped[str | None]  = mapped_column(Text)        # dedup / tracking key
   source_url:      Mapped[str | None]  = mapped_column(Text)        # what it was downloaded from
   ```
   Index `content_sha256`. Keep `consent` NOT NULL — the repo supplies an
   explicit internal-analysis consent JSONB for auto candidate downloads
   (`{"basis": "internal_analysis", "recorded_at": <iso>}`), so no consent
   schema change.
2. **`candidates`** — add a unique constraint for idempotent upserts:
   `UniqueConstraint("analysis_job_id", "candidate_url")`.
3. **`enums.EvidenceKind`** — add `DESCRIPTION_COS = "description_cos"` (kind is
   stored as Text, so no migration for this — enum only).

Migration:
```bash
uv run alembic revision --autogenerate -m "media_assets storage/sha256 + candidate uniq"
# review the file; expected ops:
#   op.add_column('media_assets', sa.Column('storage_key', sa.Text(), nullable=True))
#   op.add_column('media_assets', sa.Column('content_sha256', sa.Text(), nullable=True))
#   op.add_column('media_assets', sa.Column('source_url', sa.Text(), nullable=True))
#   op.create_index('ix_media_assets_sha256', 'media_assets', ['content_sha256'])
#   op.create_unique_constraint('uq_candidate_job_url', 'candidates',
#                               ['analysis_job_id', 'candidate_url'])
uv run alembic upgrade head
```

## Step 2 — Persistence layer (`app/persistence/repo.py`, new)
One module, async functions taking an `AsyncSession`, each idempotent. Uses
PostgreSQL upserts (`insert(...).on_conflict_do_update`) where a unique
constraint exists; plain insert otherwise. Nothing else in the app opens a
session for writes except through here.

```python
from __future__ import annotations
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import database_models as m
from app.infra.logging import get_logger

log = get_logger(__name__)


async def upsert_source_video(
    session: AsyncSession, *, platform: str, platform_video_id: str,
    canonical_url: str, info: dict[str, Any],
) -> m.SourceVideo:
    stmt = insert(m.SourceVideo).values(
        platform=platform, platform_video_id=platform_video_id,
        canonical_url=canonical_url,
        title=info.get("title"), description=info.get("description"),
        channel_id=info.get("channel_id"), channel_title=info.get("uploader"),
        channel_handle=info.get("uploader_id"),
        duration_seconds=info.get("duration"),
        tags={"tags": info.get("tags")}, stats={
            "view_count": info.get("view_count"),
            "like_count": info.get("like_count"),
            "comment_count": info.get("comment_count"),
        },
        thumbnails={"thumbnail": info.get("thumbnail")},
    ).on_conflict_do_update(
        index_elements=[m.SourceVideo.platform, m.SourceVideo.platform_video_id],
        set_={"title": info.get("title"), "description": info.get("description")},
    ).returning(m.SourceVideo)
    row = (await session.execute(stmt)).scalar_one()
    log.info("db.source_video.upsert", id=str(row.id), platform_video_id=platform_video_id)
    return row


async def create_analysis_job(session, *, source_video_id: uuid.UUID) -> m.AnalysisJob:
    job = m.AnalysisJob(source_video_id=source_video_id, status="running",
                        started_at=datetime.now(UTC), enqueued_at=datetime.now(UTC))
    session.add(job); await session.flush()
    log.info("db.job.create", job_id=str(job.id))
    return job


async def set_job_status(session, job_id, status, error=None) -> None:
    await session.execute(update(m.AnalysisJob).where(m.AnalysisJob.id == job_id)
        .values(status=status, error=error, finished_at=datetime.now(UTC)))


async def create_provider_run(session, *, job_id, platform, provider) -> m.ProviderRun:
    run = m.ProviderRun(analysis_job_id=job_id, platform=platform, provider=provider,
                        state="running", started_at=datetime.now(UTC))
    session.add(run); await session.flush()
    return run


async def set_provider_state(session, run_id, state, cost_units=None, error=None) -> None:
    await session.execute(update(m.ProviderRun).where(m.ProviderRun.id == run_id)
        .values(state=state, cost_units=cost_units, error=error, finished_at=datetime.now(UTC)))


async def add_raw_observation(session, *, provider_run_id, platform, observed_url, payload) -> None:
    session.add(m.RawObservation(provider_run_id=provider_run_id, platform=platform,
                                 observed_url=observed_url, payload=payload))


async def upsert_candidate(
    session, *, job_id, source_video_id, platform, candidate_url, handle,
    hydration_source=None, evidence_hints=None, hydrated_metadata=None,
) -> m.Candidate:
    stmt = insert(m.Candidate).values(
        analysis_job_id=job_id, source_video_id=source_video_id, platform=platform,
        candidate_url=candidate_url, handle=handle, hydration_source=hydration_source,
        evidence_hints=evidence_hints, hydrated_metadata=hydrated_metadata,
    ).on_conflict_do_update(
        constraint="uq_candidate_job_url",
        set_={"handle": handle, "hydration_source": hydration_source,
              "evidence_hints": evidence_hints, "hydrated_metadata": hydrated_metadata},
    ).returning(m.Candidate)
    return (await session.execute(stmt)).scalar_one()


async def create_media_asset(
    session, *, candidate_id=None, source_video_id=None, storage_key, content_sha256,
    size_bytes, source_url, status="succeeded", retain_until=None,
) -> m.MediaAsset:
    asset = m.MediaAsset(
        candidate_id=candidate_id, source_video_id=source_video_id, status=status,
        storage_key=storage_key, content_sha256=content_sha256, size_bytes=size_bytes,
        source_url=source_url, retain_until=retain_until,
        consent={"basis": "internal_analysis", "recorded_at": datetime.now(UTC).isoformat()},
    )
    session.add(asset); await session.flush()
    log.info("db.media_asset.create", asset_id=str(asset.id), sha256=content_sha256[:12],
             storage_key=storage_key)
    return asset


async def add_evidence(session, *, candidate_id, kind, value, strength, provider_run_id=None) -> None:
    session.add(m.EvidenceItem(candidate_id=candidate_id, kind=kind, value=value,
                               strength=strength, provider_run_id=provider_run_id))


async def add_match_score(session, *, candidate_id, value, factors, score_version) -> None:
    session.add(m.MatchScore(candidate_id=candidate_id, value=value,
                             factors=factors, score_version=score_version))


async def add_opportunity_score(session, *, candidate_id, value, factors, score_version) -> None:
    session.add(m.OpportunityScore(candidate_id=candidate_id, value=value,
                                   factors=factors, score_version=score_version))


async def set_classification(session, candidate_id, classification, reason) -> None:
    await session.execute(update(m.Candidate).where(m.Candidate.id == candidate_id)
        .values(classification=classification, classification_reason=reason))
```

## Step 3 — Durable download + content hash (`app/platforms/ytdlp.py`)
Extend `download_to_storage` to (a) compute `content_sha256`, (b) write under a
**durable** prefix (not `tmp/`) so the analysis corpus is retained, (c) return
both on `DownloadResult`.

```python
import hashlib

def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

@dataclass
class DownloadResult:
    storage_key: str
    size_bytes: int
    video_id: str
    ext: str
    content_sha256: str          # NEW

# inside download_to_storage, after the file exists and before upload:
    sha = _sha256_file(filepath)
    key = f"{prefix}/{name.rsplit('.',1)[0]}-{sha[:8]}.{ext}"   # durable, sha-tagged
    await upload_file_to_storage(filepath, key)
    ...
    return DownloadResult(storage_key=key, size_bytes=size, video_id=..., ext=ext,
                          content_sha256=sha)
```
Caller passes `prefix=f"candidates/{job_id.hex}"` (durable) or
`prefix=f"source/{source_video_id.hex}"`. `media/retention.py` (a stub) is where
a future TTL sweep lives; set `media_assets.retain_until = now + MEDIA_RETENTION_DAYS`.

## Step 4 — Implement the computable-now matching signals
`scoring/confidence.py` **imports `temporal_score`/`duration_score`** — those
stubs MUST be implemented or scoring crashes. Implement these pure functions:

- **`app/matching/temporal.py`** (required):
  ```python
  def duration_score(dur_delta_seconds: float) -> float:
      d = abs(dur_delta_seconds)
      if d <= 2: return 1.0
      if d >= 60: return 0.0
      return 1.0 - (d - 2) / 58

  def temporal_score(date_delta_days: float) -> float:   # delta = candidate - source
      if date_delta_days < -7: return 0.0                # posted well BEFORE source
      if date_delta_days <= 30: return 1.0
      return max(0.0, 1.0 - (date_delta_days - 30) / 335)
  ```
- **`app/ml/embeddings.py`** — implement a cached MiniLM encoder:
  ```python
  from functools import lru_cache
  import numpy as np
  from sentence_transformers import SentenceTransformer
  from app.config import settings

  @lru_cache(maxsize=1)
  def _model() -> SentenceTransformer:
      return SentenceTransformer(settings.embedding_model)

  def embed(texts: list[str]) -> "np.ndarray":
      return _model().encode(texts, normalize_embeddings=True)
  ```
- **`app/matching/text.py`** — title + description/caption cosine:
  ```python
  from app.ml.embeddings import embed
  def cosine(a: str | None, b: str | None) -> float | None:
      if not a or not b: return None
      va, vb = embed([a, b]); return float((va * vb).sum())  # normalized → dot = cosine
  title_cosine = cosine   # alias for clarity at call sites
  ```
- **`app/matching/handle.py`** — pure Jaro-Winkler (no new dep):
  ```python
  def jaro_winkler(s1: str, s2: str) -> float: ...   # standard impl, ~30 lines
  def handle_similarity(a: str | None, b: str | None) -> float | None:
      return jaro_winkler(a.lower(), b.lower()) if a and b else None
  ```
- **`app/matching/hashtags.py`** — Jaccard over hashtag sets, minus a junk
  stoplist (`fyp, viral, foryou, foryoupage, trending`):
  ```python
  def hashtag_jaccard(a: set[str], b: set[str]) -> float | None: ...
  ```
- **`app/matching/thumbnail.py`** — pHash via `imagehash` over fetched thumbnail
  bytes; hamming → normalized:
  ```python
  import imagehash; from io import BytesIO; from PIL import Image
  def phash(image_bytes: bytes) -> str:
      return str(imagehash.phash(Image.open(BytesIO(image_bytes))))
  def hamming(h1: str, h2: str) -> int:
      return imagehash.hex_to_hash(h1) - imagehash.hex_to_hash(h2)
  ```
- **`app/matching/registry.py::available_signals`** — return the `EvidenceKind`
  list for whichever `Evidence` fields are non-`None`.

**Slots (leave stubbed, `Evidence` fields stay `None`):** `videohash`, `vpdq`,
`tmk`, `audio_fp`, `ocr`, full `transcript` — these need ffmpeg/fpcalc + the
media pipeline (next phase). `confidence.py` already drops missing signals.

## Step 5 — Scoring wiring (`app/scoring/`)
- **`classify.py`** — implement the six-way rule (§7.4): map the confidence
  value + which signals were present to `official / possible_official / repost /
  possible_repost / unrelated / unknown`. Guardrails: a thumbnail-only match
  never exceeds `possible_repost`; `thin` hydration → `unknown`.
- **`explain.py`** — turn `Score.factors` (list of `(name, normalized, weight)`)
  into `evidence_items` rows (kind, value=`{raw, normalized, weight}`, strength)
  and the `match_scores.factors` JSONB. Keep the raw value beside the normalized
  one (auditor-facing).
- **`opportunity.py`** — minimal but real: score from candidate stats
  (view_count, recency) into a 0-100 `OpportunityScore`. Never merged with
  confidence.

## Step 6 — The orchestrator (`app/pipeline/orchestrator.py`, new)
The single entry the worker AND the script call. One DB transaction per job.

```python
async def run_analysis(session, *, youtube_url: str, download_candidates: bool) -> uuid.UUID:
    # 1. source
    info = await extract_info(youtube_url)
    src = await repo.upsert_source_video(session, platform="youtube",
        platform_video_id=info["id"], canonical_url=info["webpage_url"], info=info)
    job = await repo.create_analysis_job(session, source_video_id=src.id)
    bind_run(f"job:{job.id.hex[:12]}")
    log.info("analysis.start", job_id=str(job.id), url=youtube_url)

    # 2. signals + search (per platform provider_runs)
    signals = await compute_source_signals_from_url(youtube_url)
    run = await repo.create_provider_run(session, job_id=job.id, platform="tiktok", provider="searxng")
    raw_urls = await _search_tiktok(signals)
    for u in raw_urls:
        await repo.add_raw_observation(session, provider_run_id=run.id, platform="tiktok",
                                       observed_url=u, payload={"src": "searxng"})
    tiktok = dedupe([u for u in raw_urls if _TIKTOK_VIDEO_RE.search(u)])
    await repo.set_provider_state(session, run.id,
        "empty" if not tiktok else "succeeded", cost_units=len(raw_urls))
    log.info("candidates.funnel", raw=len(raw_urls), deduped=len(tiktok))

    # 3. cap: download ALL, but bounded; when over cap, cheap-rank to choose which
    to_process = tiktok
    if len(tiktok) > settings.candidate_download_max:
        looks = await asyncio.gather(*(quick_look(u) for u in tiktok))
        ranked = rank_candidates(signals, list(zip(tiktok, looks, strict=True)))
        to_process = [r.url for r in ranked[:settings.candidate_download_max]]

    # 4. per candidate: persist → download (all) → hydrate → evidence → score → classify
    for url in to_process:
        obs = await hydrate_tiktok(url)
        cand = await repo.upsert_candidate(session, job_id=job.id, source_video_id=src.id,
            platform="tiktok", candidate_url=url, handle=obs.handle,
            hydration_source=(obs.payload or {}).get("hydration_source"),
            evidence_hints=(obs.payload or {}).get("evidence_hints"),
            hydrated_metadata=obs.payload)

        if download_candidates and settings.enable_candidate_download:
            try:
                dl = await download_to_storage(url, prefix=f"candidates/{job.id.hex}",
                                               fmt=settings.candidate_download_format)
                await repo.create_media_asset(session, candidate_id=cand.id,
                    storage_key=dl.storage_key, content_sha256=dl.content_sha256,
                    size_bytes=dl.size_bytes, source_url=url,
                    retain_until=_retain_until())
            except YtdlpError as exc:
                log.error("candidate.download.fail", url=url, error=str(exc))

        ev = _build_evidence(info, obs)          # title/description/handle/duration/recency/thumb
        await _persist_evidence(session, cand.id, ev)
        score = match_confidence(ev)             # existing weighted renormalizing sum
        await repo.add_match_score(session, candidate_id=cand.id, value=score.value,
            factors=[list(f) for f in score.factors], score_version=score.score_version)
        cls, reason = classify(score, ev)
        await repo.set_classification(session, cand.id, cls, reason)
        await repo.add_opportunity_score(session, candidate_id=cand.id,
            **opportunity(obs).__dict__)
        log.info("candidate.scored.db", url=url, confidence=score.value, classification=cls)

    await repo.set_job_status(session, job.id, "succeeded")
    log.info("analysis.done", job_id=str(job.id))
    return job.id
```
- Wire `app/workers/tasks/analyze_url.py` to open a session and call
  `run_analysis` (replacing its `NotImplementedError`).
- `_build_evidence` maps source `info` + candidate `obs` into a
  `matching.registry.Evidence` using the Step-4 functions (title_cosine,
  handle_similarity, duration/recency deltas, thumbnail hamming). Record
  description_cos + hashtag_jaccard as extra `evidence_items` even though the
  v2.0 weights don't sum them (audit + foundation for a future weight version).

## Step 7 — Runnable, DB-backed script (`scripts/analyze_and_store.py`, new)
```python
async def _main(url: str, no_download: bool) -> int:
    configure_logging()
    async with get_session() as session:
        job_id = await run_analysis(session, youtube_url=url,
                                    download_candidates=not no_download)
        await session.commit()
    # read back a summary: job, candidate count, top-5 by confidence, media_assets
    ...
```
Prints the job UUID + a ranked table (candidate, confidence, classification,
storage_key). Keep the old `search_and_hydrate.py` for the no-DB quick path.

## Step 8 — Config (`app/config.py` + `.env.example`)
```python
download_all_candidates: bool = True          # download every scraped candidate (capped)
candidate_download_format: str = "best[ext=mp4]/best"   # progressive; no ffmpeg merge
candidate_storage_prefix: str = "candidates"  # durable MinIO prefix (not tmp/)
# reuse: enable_candidate_download, candidate_download_max, media_retention_days
```
`.env.example`: `DOWNLOAD_ALL_CANDIDATES=true`, note the cap
(`CANDIDATE_DOWNLOAD_MAX`) is what bounds "all".

## Step 9 — Logging (tracking)
Every write already logs (`db.*.*` in repo). Pipeline stages log with the job's
`run_id`: `analysis.start` / `candidates.funnel` / `candidate.scored.db`
(confidence + classification) / `analysis.done`. One `grep run_id=job:<hex>`
reconstructs the entire persisted run.

## Step 10 — Tests
- **Pure matching (no DB, no network):** `tests/test_matching/` —
  `test_temporal.py` (duration/temporal curves), `test_handle.py` (JW ordering),
  `test_thumbnail.py` (identical image → hamming 0), `test_text.py` (identical
  string cosine ≈ 1.0; unrelated < identical). Mark embedding tests `network`
  only if they must download the model; otherwise they run offline once cached.
- **Persistence round-trip (integration, DB-gated):** a session fixture that
  runs in a transaction and rolls back; assert `upsert_source_video` is
  idempotent, a full `run_analysis` writes job + candidates + media_assets +
  evidence_items + match_scores, and `candidates` upsert dedupes on
  `(job, url)`. Mark `network`/`integration` so the default suite stays hermetic.
- **classify.py** unit tests (guardrail: thumbnail-only ≤ possible_repost; thin → unknown).

## Step 11 — Docs
- `Docs/Plans/README.md`: Plan 07 → 🟢 Done when landed.
- `Docs/Completed/08-db-persistence-and-scoring.md` (plain language) + index row.
- README: new `persistence/` + `pipeline/` rows; note the flow reversal
  (download-all → analyze → rank) and the two tracking IDs.

## Out of scope (explicit — next phases)
- **Deep media ML**: ffmpeg/fpcalc install, keyframe/audio extraction, audio
  fingerprint, videohash/vPDQ/TMK, OCR, Whisper — the `media/` pipeline (§8).
  Their `Evidence` slots + `media_assets` columns + weights already exist.
- REST API routers (`routers/*`), arq cron wiring beyond `analyze_url`.
- Instagram/Facebook candidate download+score (same pattern; needs cookies).
- Leads/outreach drafts persistence.

## Verification
1. `uv run alembic upgrade head` applies the delta; `\d media_assets` shows
   `storage_key`, `content_sha256`, `source_url`.
2. `ruff` + `mypy app` clean; `uv run pytest` green (DB/network tests deselected).
3. **End-to-end DB run:** with Postgres+MinIO up,
   `uv run python scripts/analyze_and_store.py "https://www.youtube.com/watch?v=dQw4w9WgXcQ"`
   → prints a job UUID + a ranked candidate table.
4. **Inspect the DB** (the core deliverable):
   ```sql
   select id, status from analysis_jobs order by created_at desc limit 1;
   select candidate_url, classification from candidates where analysis_job_id = :job;
   select c.candidate_url, ms.value from match_scores ms
     join candidates c on c.id = ms.candidate_id where c.analysis_job_id = :job
     order by ms.value desc;                    -- the ranking, by real confidence
   select storage_key, content_sha256, size_bytes from media_assets
     join candidates c on c.id = media_assets.candidate_id
     where c.analysis_job_id = :job;            -- every downloaded file tracked
   select kind, value, strength from evidence_items where candidate_id = :cand;
   ```
   Confirm: one job row; a candidate row per processed URL; a media_asset row
   with a real `storage_key` + `content_sha256` for each downloaded video;
   evidence_items per sub-score; a match_score per candidate; ranking by
   `match_scores.value` puts the real `@rickastleyofficial` posts on top.
5. **MinIO:** objects exist under `candidates/<job_hex>/…-<sha8>.mp4`,
   byte-verified as real MP4s; `content_sha256` matches the stored bytes.
6. Idempotency: re-running the same job URL does not duplicate candidates
   (upsert on `(job, url)`), and `upsert_source_video` reuses the source row.
