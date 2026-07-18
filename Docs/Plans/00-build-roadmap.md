# Plan 00 — Build roadmap (phases 0–6)

**Status:** 🟡 In progress · Scaffold done (Milestone 1B). Phase 0 next.

The order is dependency-driven: prove the async spine works with real
infrastructure before building breadth. You can't score without candidates →
can't find candidates without source signals → can't get signals without
YouTube metadata → can't fetch metadata without a validated job lifecycle. Build
bottom-up along that chain.

## Phase 0 — The spine (de-risk everything) ← start here
- Apply the `0001` migration against real Postgres; add a testcontainers round-trip test. (The schema has never actually run.)
- Wire DB sessions into routers; make `POST/GET /api/analyses` persist and read real rows.
- Wire arq enqueue + a trivial `analyze_url` that only transitions state.
- Make `state/job_machine.py`, `state/provider_machine.py`, and `reaper.py` real.
- Idempotency: `_job_id` dedupe + `ON CONFLICT` upsert helpers.

**Deliverable:** submit a URL → real job moves `queued → running → succeeded` →
poll it → a crashed worker gets reaped. Fake pipeline, real machinery.

## Phase 1 — Understand the source video (§4)
- `youtube_meta.py` — `videos.list` + `channels.list` + Redis quota counter + typed `404` for private/deleted at submit time.
- `thumbnails.py` → object storage (MinIO).
- `source_signals.py` + the 24h Redis cache.
- `youtube_transcript.py` (best-effort, never fails the job).

## Phase 2 — Scoring on cheap signals (make explainability real) (§6–§7)
Built against manually-entered candidates so it doesn't block on discovery.
- `matching/registry.py` — which comparisons are possible.
- Cheap signals: text, handle, hashtags, temporal, thumbnail.
- `scoring/classify.py`, `opportunity.py`, `explain.py` (confidence already implemented).
- Persist `evidence_items` + `match_scores` + the JSONB breakdown.

**Deliverable:** paste a URL, manually add a candidate, get a real confidence
score with an auditable factor breakdown — the product's core value, provable
before discovery exists.

## Phase 3 — Discovery + scraping go live (§5)
- **Scraping foundation on Crawlee** — see [01-scraping-crawlee.md](01-scraping-crawlee.md).
- `infra/budget.py` + `serp/rotation.py` (budget-aware fallback — the tightest constraint).
- SERP backends: SearXNG (workhorse) → Serper → Brave.
- `query_builder.py` + `dedupe.py`.
- Hydration ladder: oEmbed → HTML/browser → thin. Platform adapters + contract tests.

## Phase 4 — Full auto pipeline (§11)
Wire `analyze_url.py` to run the real thing: concurrent per-platform fan-out
(steps 6–8), honest `provider_runs` close-out, dead-letter on retry exhaustion.

## Phase 5 — The expensive path: media (§8)
FFmpeg → hashing → audio index → OCR → Whisper → vPDQ/TMK on `media-worker`,
plus re-scoring on completion and the consent/retention guarantees.

## Phase 6 — Product surface + hardening
Leads, drafts, provider toggles, auth staging (API key → OIDC), deploy
(Hetzner/DO + Caddy).

## Cross-cutting (start now, don't bolt on)
Testcontainers tests per phase · observability (structlog + OTel/Prometheus) ·
structured error taxonomy · the shared `infra/http.py` client for every outbound
call · secrets (SOPS) + CI (ruff + mypy + pytest).
