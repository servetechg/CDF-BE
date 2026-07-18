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
3. **Decide.** Compare each candidate against the source across up to ten
   signals (text, handle, hashtags, thumbnail, audio, video hash, OCR,
   transcript, ...), produce a confidence score and an opportunity score,
   classify into one of six buckets, and record exactly which evidence
   produced that answer.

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
| `database_models.py` | ORM models — the system of record. Mirrors the DDL in §12 exactly: `source_videos`, `analysis_jobs`, `provider_runs`, `candidates`, `evidence_items`, `match_scores`, `opportunity_scores`, `leads`, `outreach_drafts`, `media_assets`, `audio_fingerprints`, `users`, `projects`, `audit_events`. |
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
| `source_signals.py` | Distills the source video into the signal set we search *and* compare with — computed once, cached in Redis 24h. |
| `query_builder.py` | Builds the ranked, per-platform search query battery. Most-precise-first; never `#fyp`/`#viral`. |
| `dedupe.py` | Canonicalizes and deduplicates candidate URLs coming back from search. |
| `serp/` | The search backends: `serper.py`, `brave.py`, `searxng.py` (three different cost/quality tradeoffs), `base.py` (the shared protocol + error types), and `rotation.py` (the budget-aware fallback chain — Serper → Brave → SearXNG, exhaustion is a fact recorded in `provider_runs`, never a crash). |

### `platforms/` — the blast radius (§9)

Every legally-grey call to a social platform lives here, behind an adapter
that declares a compliance tier.

| Path | Purpose |
|---|---|
| `base.py` | The `PlatformAdapter` protocol, `ComplianceTier`, and the `RawObservation` shape every adapter returns. |
| `facebook.py`, `instagram.py`, `tiktok.py` | One adapter per platform — discovery relies entirely on Google dorking since none of these expose keyword search. |
| `hydration/oembed.py` | Rung 1: TikTok's keyless oEmbed (the best hydration path in the system) and Meta's token-gated, display-only oEmbed. |
| `hydration/html_fetch.py` | Rung 2: one GET of the public page, real UA, no session. Medium ToS risk, behind `ENABLE_HTML_FETCH`. |
| `hydration/ytdlp.py` | Rung 3: `yt-dlp --dump-json`, metadata only. Behind `ENABLE_YTDLP`, default off — it's a ToS breach even for metadata. |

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
| `text.py` | Text similarity | 0.08 | MiniLM cosine + TF-IDF shingle overlap. |
| `handle.py` | Handle similarity | 0.05 | Jaro-Winkler, Levenshtein, Double Metaphone. Low weight — generic names collide. |
| `hashtags.py` | Hashtag overlap | — | IDF-weighted Jaccard — `#fyp` counts for nothing. |
| `temporal.py` | Duration + recency | 0.04 / 0.03 | Publish-date proximity, duration tolerance. |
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
| `weights.py` | Versioned weight presets. `SCORE_VERSION` lives here — retuning writes a *new* version, never mutates an old one. |
| `confidence.py` | The weighted combiner — "is this the same video?" **Missing signals are dropped, never zeroed**; the denominator renormalizes over only the weights present. `tests/test_renormalization.py` guards this — it's the most important test in the service. |
| `opportunity.py` | "Is this worth acting on?" A completely different question from confidence, with different inputs (distribution gap, engagement, contactability, recency). Never blended with confidence into one number. |
| `classify.py` | The six-way decision (`official` / `possible_official` / `repost` / `possible_repost` / `unrelated` / `unknown`). A verification badge never implies `official`; a lone thumbnail match can never exceed `possible_repost`. |
| `explain.py` | Serializes factors into the `evidence_items` + `match_scores.factors` JSONB breakdown, keeping the raw value (e.g. "Hamming distance 6") alongside the normalized one — the raw value is what an auditor actually wants to see. |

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
| `job_machine.py` | `analysis_jobs` transitions: `queued → running → succeeded / partial / failed / cancelled`. |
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
`search`, `media`) and container-specific notes.

## Where things stand

Milestone **1B** (current, per §18 of the design doc): all three process
entrypoints exist in one image, the REST surface and schema are wired end to
end, and the state machines are real. Providers, discovery, matching, and
scoring are stubbed behind their real interfaces — `NotImplementedError`
marks exactly what Milestone 2 onward fills in. `Docs/Context/02-backend.md` §18 has
the full milestone roadmap.
