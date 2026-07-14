# cdf-backend

Takes a YouTube URL, finds where that video lives on Facebook, Instagram, and
TikTok, decides how sure it is about each finding, explains why, and turns the
good ones into outreach drafts.

This repo is the backend only — the REST API, the database schema, the job
lifecycle, every outbound network call, all similarity computation, all scoring,
and the deep media pipeline.

## One codebase, three processes

| Process | Command | Queue | Sizing |
|---|---|---|---|
| `api` | `uv run api` | — | ~0.5 vCPU / 512 MB–1 GB |
| `worker` | `uv run arq app.workers.main.WorkerSettings` | default | ~1–2 vCPU / 2 GB |
| `media-worker` | `uv run arq app.workers.media.WorkerSettings` | `media` | ~2–4 vCPU / 4–8 GB + scratch disk |

The isolation is by **queue**, not by service. Searching and hydrating is
I/O-bound and finishes in seconds; FFmpeg and Whisper are CPU-bound and take
minutes. If they shared a worker, one transcription would block the queue and
every user would sit staring at a spinner. `media-worker` runs at concurrency 1
because a single media job will use every core it can get.

## Getting started

```bash
cp .env.example .env

uv sync                      # base deps: api + worker
uv sync --extra ml           # + MiniLM embeddings (pulls torch)
uv sync --extra media        # + Whisper / OCR / videohash

docker compose up -d postgres redis minio
uv run api                   # http://localhost:8000/api/health
```

The `media` extra also needs the `ffmpeg` and `fpcalc` binaries on PATH
(`apt install ffmpeg libchromaprint-tools`). The `media` Docker stage has both.

See [DOCKER.md](DOCKER.md) for the container workflow.

## Dependency layout

Base dependencies are what `api` and `worker` need, and nothing more. torch,
Whisper, and PaddleOCR live in the `ml` and `media` extras so the two lean
images never carry gigabytes they don't import.

## Constraints worth knowing before you touch anything

- **No paid AI or data APIs.** No LLM keys, no AcoustID. The audio fingerprint
  index is local Postgres. Outreach drafts are Jinja2 templates, not an LLM —
  a model will happily accuse a stranger of theft on 61% confidence.
- **Missing signals are dropped, never zeroed.** A candidate nobody ran media
  analysis on gets scored fairly on the evidence that *does* exist. Scoring a
  missing factor as zero says "this is not your video" when the truth is "we
  didn't look."
- **`empty` is not `failed`.** "We searched Facebook and genuinely found
  nothing" and "our Facebook search broke" look identical and mean opposite
  things. The provider state machine keeps them apart.
- **All ToS risk is confined to two directories** — the platform adapters and
  the SERP backends. Nothing else may open a socket to the outside world.
