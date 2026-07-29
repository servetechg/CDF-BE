# cdf-backend

Takes a YouTube URL, finds where that video lives on Facebook, Instagram, and
TikTok, decides how sure it is about each finding, explains why, and turns the
good ones into outreach drafts.

Full design and rationale: [Docs/Context/02-backend.md](Docs/Context/02-backend.md). This
README is the map of the code — what lives where, and what each folder is
*for*. Section references (`§4.1`, `§7.3`, ...) point back into that doc.

- **[Docs/Plans/](Docs/Plans/README.md)** — what we're building next, and in what order.
- **[Docs/Completed/](Docs/Completed/README.md)** — what's already built, explained in plain language.

## What this service does

1. **Understand the source video.** Pull YouTube's official metadata + a
   best-effort transcript — the "reference copy" everything else compares
   against.
2. **Find candidates.** None of Facebook, Instagram, or TikTok expose a
   public search API, so we search *Google* for pages on those platforms and
   fetch a bit of metadata about each result. A candidate at this stage is a
   lead, not an answer.
3. **Decide.** Compare each candidate against the source across up to twelve
   signals (text, handle, hashtags, sound match, entity overlap, thumbnail,
   audio, video hash, OCR, transcript, ...), produce a confidence score and
   an opportunity score, classify into one of six buckets, and record
   exactly which evidence produced that answer.

## Runtime shape

One codebase, one Docker image, **three process entrypoints**, isolated by
queue rather than by service (see [DOCKER.md](DOCKER.md)):

| Process | Entrypoint | Does | Sizing |
|---|---|---|---|
| `api` | `uv run api` (`app.main:run`) | REST boundary. Validates, enqueues, reads results back. No heavy work. | ~0.5 vCPU / 512MB–1GB |
| `worker` | `arq app.workers.main.WorkerSettings` | The default queue: YouTube metadata → search → hydration → scoring. I/O-bound, fast. | ~1–2 vCPU / 2GB |
| `media-worker` | `arq app.workers.media.WorkerSettings` | The `media` queue only, concurrency 1: FFmpeg, hashing, audio fingerprinting, OCR, Whisper. Slow, CPU-hungry, user-triggered. | ~2–4 vCPU / 4–8GB |

## Folder-by-folder

Everything below lives under `app/`. Three rules cut across all of it (§3, §9):

- **`platforms/`, `discovery/serp/`, and `scraping/` are the only places
  allowed to open a socket to the outside world.** If you're asking "what
  could get us blocked", the answer is always inside one of these three
  directories. `scraping/` was added deliberately in
  [Docs/Plans/01-scraping-crawlee.md](Docs/Plans/01-scraping-crawlee.md) — it
  wraps [crawlee](https://crawlee.dev) and is the one place allowed to reach
  into the HIGH-risk compliance tier (§9: real browser automation,
  fingerprinting, proxy rotation), and only when
  `ENABLE_BROWSER_SCRAPING=true`.
- **`matching/` and `scoring/` never touch the network.** They're pure
  functions of data already in Postgres/Redis — deterministic, cheap to
  re-run, easy to test.
- **`discovery/` produces candidates; only `scoring/` may change a
  candidate's `classification`.** A candidate starts life as `unknown` and
  stays that way until scoring says otherwise.

### Core (top-level `app/` files)

| File | Purpose |
|---|---|
| `config.py` | Every env var and feature flag, in one `Settings` object. Nothing outside this file should call `os.getenv` directly. |
| `db.py` | The async SQLAlchemy engine, session factory, and declarative `Base`. Shared by all three processes. |
| `database_models.py` | ORM models — the system of record. The clean 7-table schema (§12, revised in [Plan 07](Docs/Plans/07-db-persistence-and-scoring.md)): `youtube_videos`, `analysis_runs`, `searches`, `search_results`, `candidate_videos` (with confidence/opportunity folded in), `downloaded_videos`, `match_signals`. Account/outreach/deep-media tables are deferred to the phases that need them. |
| `models.py` | Pydantic DTOs — the API request/response contract. A router never returns an ORM model directly; it maps into one of these first. |
| `enums.py` | Every enum used in the schema or API: `JobStatus`, `ProviderState` (the nine states, §5.5), `Classification` (the six buckets, §7.4), `EvidenceKind`, etc. |
| `main.py` | Process 1 entrypoint — the FastAPI app, router registration, and the `uv run api` / Docker CMD target. |

### `routers/` — the REST boundary (process `api`)

One file per resource, matching §10 of the design doc. Validates input,
talks to Postgres for reads, enqueues arq jobs for writes that need work
done — never does the work itself.

| File | Endpoints |
|---|---|
| `analyses.py` | `POST/GET /api/analyses` — create and read analysis jobs. |
| `candidates.py` | Review actions (`accept`/`reject`), manual candidate entry, rescore trigger. |
| `leads.py` | Lead CRUD. |
| `drafts.py` | Outreach draft generation + editing. |
| `media.py` | Trigger deep media analysis (with consent), check status, delete. |
| `providers.py` | Quota/budget status, provider on/off toggles. |
| `health.py` | `GET /api/ready` — checks Postgres + Redis. (`/api/health` liveness lives in `main.py` for the compose healthcheck.) |

### `workers/` — processes 2 and 3

| Path | Purpose |
|---|---|
| `main.py` | Process 2 — the default queue's `WorkerSettings`. I/O-bound: never imports `app.media` or `app.ml`. |
| `media.py` | Process 3 — the `media` queue only, at concurrency 1 (`MEDIA_WORKER_CONCURRENCY`). The *only* process allowed to import Whisper/PaddleOCR/the `[media]` extras. |
| `tasks/analyze_url.py` | **The main job.** Orchestrates the whole find-and-decide pipeline end to end (§11). |
| `tasks/hydrate_candidate.py` | Single-URL enrichment — manual entry, per-candidate retries. |
| `tasks/score_candidates.py` | Runs scoring for a batch of candidates. |
| `tasks/analyze_media.py` | The deep media pipeline entrypoint (§8's nine steps). |
| `tasks/purge_media.py` | Scheduled retention cleanup — deletes media past its TTL. |

### `ingest/` — understand the source video (§4)

| File | Purpose |
|---|---|
| `url_parser.py` | Turns any YouTube URL into an 11-char video ID. The highest-leverage code in the service: looking up by ID costs 1 quota unit, searching costs 100. |
| `youtube_meta.py` | `videos.list` + `channels.list`, with our own Redis quota counter (Google never tells you what's left). |
| `youtube_transcript.py` | Tiered, best-effort transcript: transcript-api → yt-dlp → give up. A missing transcript is never a job failure. |
| `thumbnails.py` | Downloads every thumbnail resolution — a repost's thumbnail might be a crop of any of them. |

### `discovery/` — find candidates (§5)

| Path | Purpose |
|---|---|
| `source_signals.py` | Distills the source video into the signal set we search *and* compare with — computed once, cached in Redis 24h. `build_source_signals()` reads the **full yt-dlp `info` dict** (title, description, tags), not just oEmbed, so `distinctive_phrase`/`noun_chunks`/`rare_hashtags` are actually populated ([Plan 08](Docs/Plans/08-gemini-queries-and-matching.md) — these were permanently empty before). |
| `query_builder.py` | Builds the ranked, per-platform search query battery. Most-precise-first; never `#fyp`/`#viral`. |
| `llm_queries.py` | Gemini-generated search queries ([Plan 08](Docs/Plans/08-gemini-queries-and-matching.md)) — an *optional enhancement* over `query_builder.py`, never a replacement path the pipeline depends on. `site:` scoping is applied by our code, never trusted to the model; every failure (no key, HTTP error, quota, malformed JSON, kill-switch off) falls back to `query_builder.py` silently. Results are Redis-cached per video so re-analysis costs zero Gemini quota. |
| `dedupe.py` | Canonicalizes and deduplicates candidate URLs coming back from search. |
| `candidate_ranker.py` | Cheap, network-free pre-filter ([Plan 06](Docs/Plans/06-tiktok-download-and-ranking.md)) — scores candidates on handle match, official-account signal, TikTok sound/music match, and caption overlap, with plain-English reasons per score. Every hydrated candidate gets downloaded ([Plan 09](Docs/Plans/09-scale-discovery-and-persistence.md) — up to `CANDIDATE_DOWNLOAD_MAX`, default 500); this ranker now only decides *download order* (most-promising-first), so an interrupted run has already fetched the best candidates. |
| `serp/` | The search backends: `serper.py`, `brave.py`, `searxng.py` (three different cost/quality tradeoffs), `base.py` (the shared protocol + error types), and `rotation.py` (the budget-aware fallback chain — Serper → Brave → SearXNG, exhaustion is a fact recorded in `provider_runs`, never a crash). |

### `platforms/` — the blast radius (§9)

Every legally-grey call to a social platform lives here, behind an adapter
that declares a compliance tier.

| Path | Purpose |
|---|---|
| `base.py` | The `PlatformAdapter` protocol, `ComplianceTier`, and the `RawObservation` shape every adapter returns. |
| `facebook.py`, `instagram.py`, `tiktok.py` | One adapter per platform — discovery relies entirely on Google dorking since none of these expose keyword search. TikTok's ladder is yt-dlp-primary, scraper-secondary, oEmbed-baseline ([Plan 06](Docs/Plans/06-tiktok-download-and-ranking.md)) — ordered by which tool is most capable for the task, not availability order. |
| `hydration/oembed.py` | Rung 1: TikTok's keyless oEmbed (the best hydration path in the system) and Meta's token-gated, display-only oEmbed. |
| `hydration/html_fetch.py` | Rung 2: one GET of the public page, real UA, no session. Medium ToS risk, behind `ENABLE_HTML_FETCH`. |
| `hydration/ytdlp.py` | Rung 3: `yt-dlp --dump-json`, metadata only. Behind `ENABLE_YTDLP` (default **on**, kill-switch only — see [Plan 04](Docs/Plans/04-ytdlp-download.md)) — it's a ToS breach even for metadata. |
| `ytdlp.py` | The real video-file download path ([Plan 04](Docs/Plans/04-ytdlp-download.md)) — `yt-dlp` as a subprocess, resolving CDN-protected URLs (headers/impersonation) and uploading the result to MinIO. Self-heals: pip/uv-updates and retries once on failure, plus a daily scheduled update via `arq` cron. |

### `scraping/` — the Crawlee foundation ([Plan 01](Docs/Plans/01-scraping-crawlee.md))

Wraps [crawlee](https://crawlee.dev) behind one interface; nothing else in the
codebase imports `crawlee` directly. Two engines, selected per call or via
`SCRAPING_DEFAULT_ENGINE`:

| File | Purpose |
|---|---|
| `engine.py` | The crawler factory. `build_http_crawler()` — TLS/JA3 Chrome-impersonating HTTP client, no browser. MEDIUM risk (§9), always available, the default. `build_browser_crawler()` — real Playwright browser with fingerprinting, sessions, and block-retry on by default. HIGH risk (§9); raises `ScrapeFailed` unless `ENABLE_BROWSER_SCRAPING=true`. |
| `scraper.py` | The public `fetch()` / `fetch_many()` API. Never raises on a per-URL failure — returns a `ScrapeResult` with `ok=False` and a typed `error` instead, so a batch can partially succeed. |
| `download.py` | Streams a media URL to object storage under `tmp/`, size-capped by `MEDIA_MAX_UPLOAD_BYTES`, so `media/retention.py`'s cleanup applies to scraped downloads too. |
| `models.py` | `ScrapeResult`, `Engine` (`"http" \| "browser"`), and the `Extractor` callable type callers implement per engine. |
| `errors.py` | `ScrapeBlocked`, `ScrapeTimeout`, `ScrapeFailed` — typed failures, consistent with `platforms/base.py`'s contract. |

**No platform-specific (FB/IG/TikTok) logic lives here yet** — this is the
foundation `platforms/hydration/` will call into in a future plan. Proven by
`scripts/scrape_smoke.py` and `tests/test_scraping_smoke.py` (network-tagged,
deselected by default — run with `uv run pytest -m network`).

### `matching/` — decide: compare candidate vs. source (§6)

Pure, network-free comparison functions. `registry.py` decides which of the
ten are computable for a given candidate's evidence.

| File | Signal | Weight | Notes |
|---|---|---|---|
| `registry.py` | — | — | The `Evidence` shape + which comparisons are possible with what's on hand. |
| `textnorm.py` | — | — | Shared text cleanup ([Plan 08](Docs/Plans/08-gemini-queries-and-matching.md)) — strips emoji, URLs, @mentions, #hashtags, and platform boilerplate ("Official Video", "4K Remaster") before any text signal below compares two strings. |
| `text.py` | Text similarity | 0.08 (v3.0) | MiniLM cosine over `textnorm`-cleaned text + TF-IDF shingle overlap. |
| `handle.py` | Handle similarity | 0.05 | Jaro-Winkler, Levenshtein, Double Metaphone. Low weight — generic names collide. |
| `hashtags.py` | Hashtag overlap | 0.04 (v3.0) | IDF-weighted Jaccard — `#fyp` counts for nothing. Recorded-only (weight 0) under `v2.0`. |
| `entities.py` | Entity/keyword overlap | 0.10 (v3.0) | New in [Plan 08](Docs/Plans/08-gemini-queries-and-matching.md) — proper nouns, numbers, and scorelines (e.g. "Ronaldo", "2-1") shared between source and candidate text. Containment-based with damping, not plain Jaccard, since captions are much shorter than titles; a single shared entity earns only half credit so a coincidence can't look like strong evidence. |
| `sound.py` | TikTok sound/music match | 0.12 (v3.0) | New in [Plan 08](Docs/Plans/08-gemini-queries-and-matching.md) — compares the TikTok clip's `♬` sound/music name against the source title/channel. Previously fetched for ranking and then discarded before scoring; ignores TikTok's `original sound - <user>` placeholder (means nothing about the source). |
| `temporal.py` | Duration + recency | 0.03 / 0.02 | Publish-date proximity, duration tolerance. |
| `thumbnail.py` | Thumbnail pHash | 0.10 | Min Hamming distance across every source resolution. |
| `videohash.py` | Frame-sequence hash | 0.15 | Media path only. Robust to re-encoding; not to reversal/rotation. |
| `vpdq.py` | Clip matching | — | Media path only. Meta's open-source tool — catches clips/compilations. |
| `tmk.py` | Whole-video signature | 0.25 | Media path only. Two-phase cosine match, threshold 0.7. |
| `audio.py` | Audio fingerprint | 0.30 | Media path only. **The strongest signal** — our own local Chromaprint index. |
| `ocr.py` | Burned-in text | — | Media path only. PaddleOCR spans vs. source captions. |
| `transcript.py` | Transcript similarity | — | Media path only. Embedding cosine + LCS. Dropped, not zeroed, for music-only videos. |

### `scoring/` — decide: turn comparisons into numbers (§7)

| File | Purpose |
|---|---|
| `weights.py` | Versioned weight presets. `SCORE_VERSION` lives here — retuning writes a *new* version, never mutates an old one. Current: `v3.0` ([Plan 08](Docs/Plans/08-gemini-queries-and-matching.md), adds `sound_match`/`entity_overlap` and gives `description_cos`/`hashtag_jaccard` real weight for the first time). `v2.0` stays frozen so old scores remain reproducible. |
| `confidence.py` | The weighted combiner — "is this the same video?" **Missing signals are dropped, never zeroed**; the denominator renormalizes over only the weights present. Reads its weights from `weights.py::WEIGHT_PRESETS[SCORE_VERSION]` rather than hardcoding numbers, so the two files can't silently disagree. `tests/test_renormalization.py` guards this — it's the most important test in the service. |
| `opportunity.py` | "Is this worth acting on?" A completely different question from confidence, with different inputs (distribution gap, engagement, contactability, recency). Never blended with confidence into one number. |
| `classify.py` | The six-way decision (`official` / `possible_official` / `repost` / `possible_repost` / `unrelated` / `unknown`). A verification badge never implies `official`; a lone thumbnail match can never exceed `possible_repost`. |
| `explain.py` | Serializes factors into the `match_signals` rows + the `candidate_videos.confidence_factors` JSONB breakdown, keeping the raw value (e.g. "Hamming distance 6") alongside the normalized one — the raw value is what an auditor actually wants to see. |

### `pipeline/` and `persistence/` — the conductor + the write path ([Plan 07](Docs/Plans/07-db-persistence-and-scoring.md))

Everything above this point (discovery, platforms, matching, scoring) is
network I/O or pure computation with no idea Postgres exists. `pipeline/`
is the one place that ties it all together into a persisted, trackable run;
`persistence/` is the only place that writes to Postgres.

| Path | Purpose |
|---|---|
| `pipeline/orchestrator.py` | `run_analysis()` — the real version of "THE MAIN JOB" (§11): source video → job → search/dedupe → **download every deduped candidate first** (capped, env-gated) → hydrate → compute the signals computable today → score/classify/rank. The download-before-rank order is deliberate: deep ML later needs the file on disk, not just a URL, so Plan 06's cheap ranker is now demoted to only deciding *which* candidates to download when there are more than the cap. |
| `persistence/repo.py` | Every `INSERT`/`UPDATE` in the service goes through here — idempotent upserts (`ON CONFLICT DO UPDATE`) keyed on real unique constraints, so a crash-retry or a duplicate enqueue never duplicates rows. |

**Two tracking IDs, by design:** `analysis_runs.id` (UUID) is the *process*
key — every row FKs back to it, and logging binds `run_id=run:<hex12>` so one
run's whole journey greps out of the logs. `downloaded_videos.content_sha256`
is the *content* key — a SHA-256 of the downloaded bytes, so identical videos
found via different URLs/runs are recognized as identical.

### `media/` — the expensive path (§8)

Runs only on `media-worker`, only on explicit user request, only with
consent recorded (`media_assets.consent` is `NOT NULL` — a hard stop).

| File | Purpose |
|---|---|
| `pipeline.py` | The orchestrated nine-step run (download → probe → extract → hash → signatures → audio → OCR → transcribe → persist). |
| `ffmpeg.py` | `ffprobe`, keyframe extraction, PCM WAV for Whisper, thumbnail marks. |
| `hashing.py` | Per-keyframe pHash → aggregate 64-bit videohash. |
| `signatures.py` | Generates vPDQ and TMK+PDQF signatures from extracted frames. |
| `audio_fp.py` | `fpcalc` → Chromaprint fingerprint, ready for `audio_fingerprints`. |
| `ocr.py` | PaddleOCR over sampled frames. |
| `transcribe.py` | faster-whisper, loaded lazily — only ever in this process. |
| `storage.py` | MinIO/S3: `tmp/{asset}/` → `processed/{asset}/`. |
| `retention.py` | Temp is always deleted, success or failure; processed artifacts get a 7-day TTL (`MEDIA_RETENTION_DAYS`). |

### `drafts/` — outreach drafts (§13)

| Path | Purpose |
|---|---|
| `renderer.py` | Selects and renders a Jinja2 template by `(classification, tone)`. **No LLM** — an LLM would happily fabricate an accusation for a 61%-confidence match; a template structurally cannot. |
| `templates/*.j2` | One template per `(classification, tone)` pair. `possible_*` classifications only have hedged phrasing available — that's enforced by which templates exist, not by a runtime check. |

### `state/` — lifecycle machines

| File | Purpose |
|---|---|
| `job_machine.py` | `analysis_runs` transitions: `queued → running → succeeded / partial / failed / cancelled`. |
| `provider_machine.py` | The nine `provider_runs` states (§5.5). The distinction that matters: `empty` ("we searched and found nothing" — a real answer) vs. `failed` ("our search broke") — conflating them is how a product loses trust. |
| `reaper.py` | Sweeps rows stuck in `running` after a heartbeat timeout — a crashed worker must not leave a job hanging forever. |

### `ml/` and `infra/` — shared plumbing

| Path | Purpose |
|---|---|
| `ml/embeddings.py` | `sentence-transformers/all-MiniLM-L6-v2`, loaded once and kept warm. Local only — no paid AI APIs, ever. |
| `ml/weights/` | Model weights (MiniLM, PP-OCRv4, faster-whisper), pulled at build time. |
| `infra/ratelimit.py` | Redis token buckets for every rate-limitable outbound client. |
| `infra/budget.py` | Per-job and per-day search/quota budget counters, backed by Redis. |
| `infra/cache.py` | The 24h Redis source-signal cache (§4.5) — what makes a media-triggered re-score nearly free. |
| `infra/http.py` | The shared `httpx.AsyncClient` + tenacity retry policy every outbound call goes through. |
| `infra/logging.py` | structlog configuration + a PII-scrubbing processor (public profile data is still GDPR/CCPA-regulated). |

### `alembic/` — migrations

`env.py` is async and reads `DATABASE_URL` from `app.config.settings` — there
is exactly one source of truth for the connection string, `alembic.ini` does
not carry it. `versions/20260616_0001_initial_schema.py` creates every table
in `database_models.py`.

### `tests/`

Mirrors the design doc's testing section (§17) file-for-file. Tests for code
that's implemented (`test_url_parser.py`, `test_confidence.py`,
`test_renormalization.py`, `test_provider_machine.py`) run for real; tests
for pipeline stages that are still `NotImplementedError` stubs are marked
`@pytest.mark.skip` with a reason pointing at the milestone that will
implement them, so `pytest` output honestly reflects what's real.

`tests/corpus/` is reserved for the labeled repost / non-repost pairs that
drive weight-tuning (§17) — every weight change must be justified against
this corpus, not intuition.

### `scripts/`

Standalone runnable utilities that aren't part of the app's process entrypoints.

| File | Purpose |
|---|---|
| `scrape_smoke.py` | CLI proof of the `scraping/` foundation — `uv run python scripts/scrape_smoke.py <url> --engine http\|browser`. |

## Getting started

```bash
# Install deps (uv manages the venv from pyproject.toml / uv.lock)
uv sync --dev

# Optional: the scraping foundation (crawlee). Skip if you're not touching
# app/scraping/ — it pulls Playwright + a ~340MB Chromium binary.
uv sync --extra scraping
uv run playwright install chromium

# Copy env template
cp .env.example .env
# Optional: paste a free Google AI Studio key (https://aistudio.google.com/apikey)
# into GEMINI_API_KEY for better search queries. Not required — the pipeline
# runs fully without it (falls back to the rule-based query builder).

# Bring up infra (Postgres, Redis, MinIO)
docker compose up -d postgres redis minio

# Apply migrations
uv run alembic upgrade head

# Run the API
uv run api

# Run tests (network-tagged tests, e.g. scraping smoke tests, are deselected
# by default — add `-m network` to include them)
uv run pytest

# Lint
uv run ruff check app tests scripts
```

See [DOCKER.md](DOCKER.md) for the full compose profile breakdown (`workers`,
`search`, `media`) and container-specific notes, and [DATABASE.md](DATABASE.md)
for what every table/field means and how to browse the data locally.

## Docker basics — day-to-day commands

Six infra containers back local development: **Postgres** (5433 on the
host — see the note below), **Redis** (6379), **MinIO** (9000 API / 9001
console), **minio-init** (creates the bucket, then exits), **pgAdmin**
(5050), **SearXNG** (8888). You don't need to touch the app containers
(`api`/`worker`/`media-worker`) for normal dev — run those with `uv run`
instead; Docker is just for the stateful infra they depend on.

```bash
# Start the infra (only starts what's not already running — safe to re-run)
docker compose up -d postgres redis minio minio-init pgadmin searxng

# Check what's running and whether it's healthy
docker compose ps

# Tail logs for one service (Ctrl+C to stop watching, doesn't stop the container)
docker compose logs -f postgres

# Stop the containers, keep their data
docker compose stop

# Start them again after `stop` (no rebuild, fast)
docker compose start

# Remove the containers too
docker compose down

# Remove the containers AND anonymous named volumes (model_cache, media_scratch,
# worker_scratch — pure caches/scratch, safe to lose). Postgres/MinIO/pgAdmin data
# is NOT affected — it's a bind mount to ./data, not a named volume, specifically
# so this command can never delete it (Docs/Plans/09). Back up by copying ./data.
docker compose down -v
```

**Port note:** Postgres is mapped to **`5433`** on this machine, not the
default `5432` — a different, unrelated Postgres install already occupies
5432 here. If you're setting this up somewhere else and get a port conflict,
change `POSTGRES_PORT` in `.env` (and update `DATABASE_URL` to match) rather
than fighting over 5432.

**Connecting to Postgres directly** (without pgAdmin):
```bash
docker exec -it cdf-backend-postgres-1 psql -U cdf -d cdf
```

**Browsing the downloaded video files:** open **http://localhost:9001**
(MinIO's web console) — login `minioadmin` / `minioadmin` — bucket `cdf-media`.

**Browsing the database:** open **http://localhost:5050** (pgAdmin, login
`admin@cdf-backend.example` / `local_dev_password` by default — see
`PGADMIN_EMAIL`/`PGADMIN_PASSWORD` in `.env`). The `cdf (compose)` server is
pre-registered (`docker/pgadmin/servers.json`); you'll be prompted for the DB
password on first connect — same as above, `local_dev_password`.

See [DOCKER.md](DOCKER.md#durable-data-docsplans09) for where this data
physically lives on disk and how to migrate it from an older, pre-Plan-09
setup that used named volumes.

## Logs & debugging

Every process (API, both workers, every `scripts/*.py`) traces its own
run end-to-end through [`app/infra/logging.py`](app/infra/logging.py) — see
[Plan 05](Docs/Plans/05-observability-logging.md) /
[Completed 06](Docs/Completed/06-observability-logging.md) for the full design.

- **Terminal** — readable, colored step-by-step events as the run happens.
- **Files** — `logs/cdf.log` (every event, JSON) and `logs/cdf.errors.log`
  (warnings/errors only), both rotating (`LOG_FILE_MAX_BYTES` /
  `LOG_FILE_BACKUPS`).
- **`LOG_LEVEL=DEBUG`** in `.env` surfaces third-party detail (Crawlee,
  httpx, yt-dlp) that's quieted by default.
- **`LOG_FORMAT=json`** switches the *terminal* to the same JSON the files
  use — useful when piping into another tool instead of reading by eye.

Every log line from one run shares a `run_id`, so `grep run_id=<id>
logs/cdf.log` pulls that run's complete story out of a busy log file.

## For frontend developers — the process, end to end

There's no REST API wired up yet (`routers/*.py` are stubs — see "Where things
stand" below), so today the pipeline is driven by a script, not HTTP. This
section is here so a frontend developer can design a UI against the *real*
shape of the process now, ahead of the API landing.

**The flow, one YouTube URL in, a ranked list of TikTok candidates out:**

```
1. Submit a YouTube URL
       ↓
2. We pull that video's own metadata (title, channel, description, tags)
       ↓
3. We build several search queries from that metadata and search for
   TikTok posts that might be reposts of it (typically 5–6 searches)
       ↓
4. Every raw hit gets deduplicated down to real, unique TikTok video URLs
       ↓
5. We download each candidate video (bounded by a cap) and compare it
   against the source across ~7 signals (text, handle, hashtags, sound,
   shared names/scores, thumbnail, duration, post date)
       ↓
6. Each candidate gets TWO independent numbers:
     - confidence  (0–100): "is this really the same video?"
     - opportunity (0–100): "is this worth acting on?" (view count,
       whether the account is reachable, how recent it is)
   These are never combined — a certain-but-worthless finding (e.g. a
   dead account) should not look good just because confidence is high.
7. Each candidate also gets ONE verdict, in plain language:
     official | possible_official | repost | possible_repost |
     unrelated | unknown
```

**What a "run" is, and why the UI needs that concept:** one submitted
YouTube URL = one **run** (`analysis_runs` row, a UUID). Every candidate,
every search query, every downloaded file belongs to exactly one run — so a
results screen is naturally "pick a run, see its candidates," and a re-run of
the same video is a new run, not an update to the old one (old results always
stay intact and comparable).

**Fields worth building UI around** (see [DATABASE.md](DATABASE.md) for the
full field-by-field reference):

| What the UI needs | Where it comes from |
|---|---|
| Run status (in progress / done / failed) | `analysis_runs.status` |
| The ranked candidate list | `candidate_videos`, sorted by `confidence` desc |
| The verdict badge per candidate | `candidate_videos.classification` |
| "Why did this score what it scored" (an expandable breakdown) | `match_signals` rows for that candidate — one row per comparison, each with a human-readable raw value (e.g. "thumbnail Hamming distance 6") alongside its 0–1 weighted contribution |
| A playable/downloadable copy of the candidate video | `downloaded_videos.storage_key` (MinIO object path) |
| Which search phrasing actually found this candidate | `searches.query` / `query_source` joined via `search_results` |

**Not yet available, so don't design around them yet:** authentication/
multi-user accounts, outreach draft generation/sending, and a live REST API
(the routers exist as file stubs but return nothing real yet) — see
[Docs/Plans/README.md](Docs/Plans/README.md) for what's next.

## Where things stand

Milestone **1B→2** (per §18 of the design doc): all three process
entrypoints exist in one image, and the full YouTube→TikTok find-and-decide
loop is real and persisted end to end — search (rule-based, optionally
Gemini-enhanced), download, hydration, the signals computable without deep
media (title/description/handle/hashtag/duration/recency/thumbnail/sound/
entity-overlap), scoring (`v3.0`), classification, and opportunity all write
to Postgres via `app/pipeline/orchestrator.py` (see
[Plan 07](Docs/Plans/07-db-persistence-and-scoring.md) and
[Plan 08](Docs/Plans/08-gemini-queries-and-matching.md)). What's still
`NotImplementedError`: the REST routers (`routers/*.py` — the pipeline is
driven by `scripts/analyze_and_store.py`, not the API, for now), Instagram/
Facebook candidate download+scoring, and the deep media-pipeline signals
(audio fingerprint, video hash, OCR, transcript — need ffmpeg/fpcalc, a
separate future build). `Docs/Context/02-backend.md` §18 has the full
milestone roadmap.
