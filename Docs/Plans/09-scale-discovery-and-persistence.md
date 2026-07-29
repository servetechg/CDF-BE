# Plan 09 — Scale discovery to 5×100, download+persist everything, durable Docker data

**Status:** 🟢 Done · **Belongs to:** Phase 2 (discovery volume) + infra hardening

## Context

Before this plan, one analysis run found almost nothing: 5 Gemini (or 6 rule-based)
queries against SearXNG, each capped to a single un-paginated page sliced to 10
results client-side, filtered to real TikTok video URLs, deduped, then hard-truncated
to `candidate_download_max = 5` before any hydration/scoring/download happened. The
owner asked for five Gemini-generated queries per run, each yielding at least 100
results, so a run surfaces on the order of 500 TikTok candidates — every one hydrated,
downloaded, and scored, not just the first five URLs SearXNG happened to return.

Separately, `docker-compose.yml` put Postgres and MinIO data on anonymous named
volumes. `docker compose down -v` (or a stray volume prune) could silently delete
every analysis run and every downloaded video with no warning. With runs now
producing hundreds of downloaded files and thousands of DB rows, losing that on a
routine teardown is a much bigger problem than it was at 5 candidates/run.

## Decisions locked

1. **Download every hydrated candidate**, not just the top-N by confidence (owner
   decision — deep ML analysis later needs the bytes for as many candidates as
   possible, not just the likely winners).
2. **Hydrate/download/score concurrently with bounded concurrency**, batch-committed,
   not sequentially — sequential processing of ~500 candidates does not finish in a
   usable amount of time.
3. **TikTok only for now.** The pipeline code is made platform-generic (a
   `_PLATFORM_VIDEO_RE` / `_HYDRATORS` dict keyed by platform), but only `"tiktok"`
   is wired — Instagram/Facebook hydration is still unimplemented, out of scope here.
4. **Postgres + MinIO + pgAdmin get durable bind mounts** under `./data/`, not named
   volumes. pgAdmin is added as a container (there was none before; docs assumed a
   host install).
5. **The pipeline becomes staged and resumable.** A crash or Ctrl-C partway through a
   ~500-candidate run must not mean starting over — each stage re-queries Postgres for
   "what still owes this work" rather than tracking progress in memory.

## What changed

### Discovery volume (`app/discovery/serp/searxng.py`, `app/discovery/llm_queries.py`)

- `searxng.search()` now pages via SearXNG's `pageno` parameter until it collects
  `settings.serp_results_per_query` (default 100) unique URLs or hits
  `serp_max_pages` (10) / two consecutive all-duplicate pages
  (`serp_stop_after_empty_pages`). Every page failure is caught and logged
  (`serp.page.fail`) without aborting the query; the actual yield is always logged
  (`serp.query.yield`) so a persistent shortfall is visible and tunable rather than
  silently accepted.
- `searxng/settings.yml` needs `server.limiter: false` (the bot limiter blocks
  programmatic `format=json` once request volume picks up) and `search.max_page: 0`
  (removes SearXNG's own pagination depth cap). **This file is owned by a different
  system user (`colord`) on the dev machine and could not be edited by this change —
  see the note in the final summary.**
- The Gemini prompt (`llm_queries.py`) was retuned for breadth over precision (each
  query now needs to sustain ~100 results, not find one exact match), and the 5
  angles are now explicitly assigned (entity+event, creator name, distinctive
  moment, sound/track, hashtag-style phrase). Cache key bumped to `llmq:v2:` so old
  narrow-phrased cached queries don't linger.

### Schema (`app/database_models.py`, `app/enums.py`, migration `0012029c4e4d`)

- `candidate_videos` gained real columns for the fields worth querying directly in
  pgAdmin: `title`, `caption`, `author_name`, `sound_name`, `duration_seconds`,
  `published_at`, `thumbnail_url`, `view_count`, `like_count`, `comment_count`,
  `share_count` — plus the resumability columns `pipeline_state`, `error`,
  `discovered_rank`, `search_id` (FK to the search that found it first).
- New `PipelineState` enum: `discovered → hydrated → downloaded → scored`, with
  `hydrate_failed` / `download_failed` / `score_failed` terminals. This is the
  resume primitive — `repo.candidates_in_state(run_id, *states)` is "what still
  owes this stage's work," read from Postgres, not tracked in memory.
- `downloaded_videos` gained a real uniqueness guarantee
  (`uq_downloaded_candidate_sha256` on `(candidate_video_id, content_sha256)`) — it
  was previously a bare INSERT with no dedupe, so a resumed download stage would
  have created duplicate rows for the same file.
- `alembic/env.py` now passes `compare_type=True` so future autogenerates catch
  column type changes, not just additions/removals.

### Orchestrator (`app/pipeline/orchestrator.py`, new `app/pipeline/batching.py`)

Rewritten from one sequential per-candidate loop inside a single long transaction
into seven explicit stages, each committing its own work:

1. `_stage_source` — pulls the source video (or, on `--resume`, reconstructs it from
   the already-persisted `YoutubeVideo` row via `_source_info_from_row`).
2. `_stage_search` — runs the 5-query battery, each query's hits committed before the
   next query starts.
3. `_stage_discover` — filters every `search_results` row for this run to real
   platform-video URLs, dedupes, and bulk-inserts up to `candidate_download_max` (500)
   candidate rows in one statement (`ON CONFLICT DO NOTHING`, so re-running this stage
   is a no-op). Ordered by `(query_rank, SERP page, SERP rank)` — **not** by
   `created_at`, because Postgres's `now()` is transaction-start time and every hit
   from one query lands in the same transaction, so same-query rows share an
   identical timestamp and can't be told apart by it (found while writing the stage's
   own tests).
4. `_stage_hydrate` — `app/pipeline/batching.run_batched` fans out the yt-dlp→scraper→
   oEmbed ladder at `candidate_hydrate_concurrency` (10), batch-committed
   (`candidate_batch_size` = 25). One candidate's hydration failure (or a JSON-
   serialization failure at persist time) is isolated to that candidate via a
   SAVEPOINT — exactly the bug found live in Plan 07, now impossible to reintroduce
   because every batch write goes through the same pattern.
5. `_stage_download` — every hydrated candidate is downloaded (owner decision:
   download-all). `candidate_ranker.rank_candidates` still runs here, but purely to
   choose download **order** (most-promising-first, network-free since it reads the
   columns `_stage_hydrate` just wrote) — a failed download doesn't block scoring,
   since scoring works from metadata alone.
6. `_stage_score` — computes a run-corpus hashtag IDF (`build_hashtag_idf`, floor of
   20 captions) before scoring, replacing the previously-inert `idf={}` that made
   `#fyp` count as much as a rare tag. `OpportunityInputs` gained `repost_comments`/
   `repost_shares` (only reliably populated now that yt-dlp's hydration payload was
   widened — see below). `_write_scores` is the shared confidence→classify→
   opportunity→persist sequence, reused by both this stage and
   `score_candidates.py`'s network-free re-score task.
7. `_stage_finish` — computes the full `pipeline_state`/`classification` breakdown
   (`repo.run_summary`) and sets the run to `succeeded`/`partial`.

`app/pipeline/batching.run_batched(items, work, on_batch, *, concurrency, batch_size,
retries)` is the shared concurrency primitive: `work` does network I/O only and
returns plain data; `on_batch` runs alone between gathers and owns the only
`AsyncSession` touches — an `AsyncSession` is not safe for concurrent coroutines, and
this split is what makes it safe.

### Wider yt-dlp hydration payload (`app/platforms/hydration/ytdlp.py`)

yt-dlp is the primary hydration rung but previously only forwarded `uploader`,
`view_count`, `like_count`, `webpage_url`. Comment/share counts existed only when the
(frequently-blocked) HTML scraper also succeeded. Widened to also carry
`comment_count`, `repost_count`, `track`/`artist`/`album`, `tags`, `upload_date`,
`width`/`height`/`fps`, `availability`. `platforms/tiktok.py`'s sound detection now
also falls back to yt-dlp's `track` field when oEmbed has no `♬` sound name.

### Docker (`docker-compose.yml`, `docker/pgadmin/servers.json`)

- `postgres` and `minio` now bind-mount `${DATA_DIR:-./data}/postgres` and
  `${DATA_DIR:-./data}/minio` instead of named volumes.
- New `minio-init` service (runs `mc mb --ignore-existing` once) — needed because
  nothing in the application ever calls `create_bucket`, so a fresh `./data/minio`
  would 404 on the first upload without it.
- New `pgadmin` service, pre-wired to the compose Postgres via a committed
  `docker/pgadmin/servers.json`, data at `${DATA_DIR:-./data}/pgadmin`. Runs as uid
  5050 (the image's fixed uid) — the bind mount must be chowned to match (a named
  volume would have hidden this requirement).
- `worker`/`media-worker` get `TMPDIR` pointed at a scratch volume — `yt-dlp`'s
  `download_to_storage` uses `tempfile.mkdtemp()`, which defaults to the container's
  writable layer; at ~500 downloads/run that bloats the image layer for no reason.
- `object_storage_bucket`'s default was `"cdf"` while `.env`/docs said `"cdf-media"` —
  fixed the config default to `"cdf-media"` so `minio-init` and the docs agree with
  what the app actually uses.

### Config (`app/config.py`, `.env`, `.env.example`)

New: `serp_results_per_query` (100), `serp_max_pages` (10), `serp_page_delay_seconds`
(0.4), `serp_stop_after_empty_pages` (2), `discovery_platforms` (`["tiktok"]`),
`candidate_hydrate_concurrency` (10), `candidate_download_concurrency` (3),
`candidate_score_concurrency` (8), `candidate_batch_size` (25),
`candidate_max_retries` (2), `data_dir`/`pgadmin_*` (Docker). Changed:
`candidate_download_max` 5→500, `score_version` "v2.0"→"v3.0" (aligning the dead
setting with what `scoring/confidence.py`'s frozen-preset module constant actually
writes — the setting itself was never read). Removed: `download_all_candidates` — the
branch it gated (rank-then-download-only-N) no longer exists; the ranker now only
decides download order.

## Out of scope

- Instagram/Facebook hydration (adapters remain `NotImplementedError` stubs).
- The volume top-up path (`tiktok:tag`/`tiktok:sound` browse via yt-dlp) for when
  SearXNG's true per-query yield falls persistently short of 100 — deferred until the
  `serp.query.yield` logs from real runs show whether it's actually needed.
- `POST /api/analyses` — still a stub; `analyze_url` (arq) and
  `scripts/analyze_and_store.py` remain the only entry points, both updated to accept
  `resume_run_id`.
- Media retention sweeping (`retain_until` is still written, still never read by
  anything).

## Verification

- `uv run alembic upgrade head` / `downgrade -1` / `upgrade head` — reversible, and a
  follow-up `alembic revision --autogenerate` reports no drift against the ORM models.
- `docker compose up -d postgres minio minio-init pgadmin` — all healthy;
  `minio-init` logs `bucket cdf-media ready`; pgAdmin serves (302 redirect to
  `/login`) and is pre-wired to the compose Postgres via `servers.json`.
- **Data survives `docker compose down -v`**: verified directly — existing Postgres
  and MinIO data were migrated from the old named volumes into `./data/postgres` and
  `./data/minio`, the stack was torn down with `-v`, brought back up, and
  `alembic current` / the MinIO bucket listing both showed the same data, unchanged.
- `uv run pytest` (non-integration + integration): 213 passed, 9 skipped, 0 failed —
  including new tests for SearXNG pagination (page increments, stop-after-duplicate-
  pages, survives a mid-pagination HTTP error), `run_batched` (concurrency cap, batch
  isolation, retry/backoff), `_stage_discover` (filter/dedupe/cap/ordering,
  resume-is-a-no-op), `_stage_hydrate` (one candidate's failure doesn't block its
  batch-mate; resume doesn't re-hydrate an already-hydrated candidate), and
  `build_hashtag_idf` (corpus floor, ubiquitous-vs-rare weighting).
- `uv run ruff check app tests scripts` — clean. `uv run mypy app` — clean except two
  pre-existing errors in files this plan never touched.

## Known limitation carried forward

`searxng/settings.yml` needed `limiter: false` and `max_page: 0` for pagination to
work reliably at volume, but the file is owned by a different local system user and
could not be written in this environment. The target content is documented in the
implementation notes; applying it requires either `sudo chown` on `./searxng/` or a
one-time manual edit before running a real 100-results-per-query search.
