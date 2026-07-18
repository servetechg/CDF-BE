# Service 1 — `web`

> **Role:** the entire user-facing surface. Next.js + TypeScript. UI only.
> **Talks to:** `api-discovery` over HTTPS. Nothing else. Ever.
> **Owns no data.** No database, no queue, no secrets beyond a public API base URL.

---

## 1. Why this is a service

`web` is the only process a human touches. It exists as its own service for three reasons:

1. **Different runtime.** Node/Next.js vs Python everywhere else. Separate image, separate dependency tree, separate release cadence.
2. **Different scaling axis.** Stateless, cacheable, CDN-friendly. It scales on request count, not on CPU or queue depth.
3. **Hard boundary discipline.** By forbidding `web` from touching Postgres or Redis directly, every read and write is forced through the REST contract in `api-discovery`. That contract stays honest because there is no back door.

The product's difficulty is in the backend. `web`'s job is to make an inherently uncertain answer — "we *think* this TikTok is a repost of your video, and here is exactly why" — legible. Its defining feature is not the URL box; it is the **evidence and factor breakdown UI**. Every score the backend emits arrives with a list of factors, each carrying a raw value, a weight, a contribution, and a reference to the evidence that produced it. If the UI renders a bare "87%", the product has failed.

---

## 2. Core features

| Feature | What it does |
|---|---|
| **URL submission** | Paste a YouTube URL, client-side pre-validate, `POST /api/analyses`, receive a `job_id`. |
| **Job polling** | Poll `GET /api/analyses/{job_id}` until the job reaches a terminal state; render partial results as they land. |
| **Candidate report** | List discovered candidates grouped by platform, each with classification badge, confidence score, opportunity score. |
| **Factor breakdown (the core UI)** | Expand any candidate to see every scoring factor: name, raw value, normalized value, weight, contribution, and a link to the raw evidence. |
| **Evidence viewer** | Show what we actually observed — SERP snippet, oEmbed payload, thumbnail side-by-side with Hamming distance, transcript excerpt, OCR spans. |
| **Manual candidate entry** | Paste any FB/IG/TikTok URL to inject a candidate into an existing job. |
| **Review actions** | Accept / reject / defer a candidate (`PATCH /api/candidates/{id}`). |
| **Deep media trigger** | Opt in to the expensive media pipeline for a candidate, with the consent checkbox the backend requires. |
| **Lead management** | Save a candidate as a lead, set status, add notes, filter and group by project. |
| **Draft editing** | Generate an outreach draft from a lead, edit it inline, save it back. |
| **Provider status** | Surface SERP budget, YouTube quota consumption, and which providers are disabled — so a thin result set is explainable, not mysterious. |

### 2.1 The uncertainty contract

Six classifications come back from the backend: `official`, `possible_official`, `repost`, `possible_repost`, `unrelated`, `unknown`. The UI must **preserve the hedge**. Concretely:

- `possible_*` renders in a visually distinct, lower-commitment style (outline badge, not solid) and its copy uses hedged language ("appears to match").
- `unknown` is not an error state and must never be styled as one. It means "hydration failed or evidence was too thin" and should carry a "retry" or "add media" affordance.
- A confidence score is **never** shown without at least the top three contributing factors visible or one click away.
- Confidence and opportunity are two independent numbers with different meanings. Never average them, never show a single blended "score".

---

## 3. Folder structure

```
apps/web/
├── package.json
├── next.config.ts
├── tsconfig.json
├── vitest.config.ts
├── eslint.config.mjs
└── src/
    ├── app/                          # Next.js App Router
    │   ├── layout.tsx
    │   ├── globals.css
    │   ├── page.tsx                  # entry: URL submission
    │   ├── analyses/
    │   │   └── [jobId]/page.tsx      # the analysis report
    │   ├── leads/
    │   │   ├── page.tsx              # lead list + filters
    │   │   └── [leadId]/page.tsx     # lead detail + drafts
    │   └── settings/
    │       └── providers/page.tsx    # provider status + toggles
    ├── components/
    │   ├── UrlSubmitForm.tsx
    │   ├── JobStatusBanner.tsx       # queued/running/partial/failed states
    │   ├── CandidateList.tsx
    │   ├── CandidateCard.tsx         # badge + scores + expand affordance
    │   ├── FactorBreakdown.tsx       # ★ the explainability table
    │   ├── EvidencePanel.tsx         # raw observation viewer
    │   ├── ThumbnailCompare.tsx      # source vs candidate + Hamming distance
    │   ├── ClassificationBadge.tsx   # encodes the hedge in its styling
    │   ├── ScorePill.tsx             # confidence | opportunity, never blended
    │   ├── ManualCandidateForm.tsx
    │   ├── MediaAnalysisTrigger.tsx  # includes the consent checkbox
    │   ├── LeadTable.tsx
    │   ├── DraftEditor.tsx
    │   └── ProviderStatusGrid.tsx
    ├── lib/
    │   ├── api.ts                    # typed fetch client — the ONLY network layer
    │   ├── types.ts                  # mirrors api-discovery's Pydantic DTOs
    │   ├── youtube.ts                # client-side pre-validation only
    │   ├── polling.ts                # backoff + terminal-state detection
    │   └── format.ts                 # score/date/duration formatting
    └── test/
        └── setup.ts
```

**Rules for this tree:**

- `lib/api.ts` is the only file permitted to call `fetch`. Components receive data as props or via hooks that wrap `api.ts`.
- `lib/types.ts` is a hand-maintained mirror of the backend's Pydantic DTOs. It is the single most drift-prone file in the repo; a contract test (§7) guards it.
- `lib/youtube.ts` does **client-side pre-validation only** — instant feedback on an obviously malformed URL. It is *not* authoritative. `api-discovery` re-parses and re-canonicalizes every URL server-side, and its answer wins. Never skip the server round-trip because the client parser was happy.

---

## 4. Key logic

### 4.1 Polling

Analysis is asynchronous and multi-stage. `POST /api/analyses` returns `202` immediately; results accumulate.

```ts
// lib/polling.ts
const TERMINAL = new Set(["succeeded", "partial", "failed", "cancelled"]);

// Backoff schedule: fast at first (YouTube metadata lands in ~2s),
// then slow down (SERP + hydration take 15-60s).
const SCHEDULE_MS = [1000, 1000, 2000, 2000, 3000, 5000, 5000, 8000];

export async function pollAnalysis(jobId: string, onUpdate: (a: Analysis) => void) {
  for (let i = 0; ; i++) {
    const analysis = await api.getAnalysis(jobId);
    onUpdate(analysis);                       // render partial results as they arrive
    if (TERMINAL.has(analysis.job.status)) return analysis;
    await sleep(SCHEDULE_MS[Math.min(i, SCHEDULE_MS.length - 1)]);
  }
}
```

Candidates appear incrementally: YouTube metadata first, then per-platform candidates as `discovery` finishes each battery, then scores as `intelligence` drains the batch. **Render every partial state.** A user staring at a spinner for 45 seconds will assume the product is broken.

### 4.2 Rendering a factor breakdown

The backend returns, per candidate:

```json
{
  "confidence": { "value": 87, "score_version": "v2.0", "factors": [
    { "name": "audio_fp",    "raw_value": true,  "normalized_value": 1.00, "weight": 0.30, "contribution": 41.1, "evidence_ref": "ev_01H..." },
    { "name": "thumb_phash", "raw_value": 6,     "normalized_value": 0.81, "weight": 0.10, "contribution": 11.1, "evidence_ref": "ev_01H..." },
    { "name": "title_cos",   "raw_value": 0.74,  "normalized_value": 0.74, "weight": 0.08, "contribution":  8.1, "evidence_ref": "ev_01H..." }
  ]}
}
```

`FactorBreakdown.tsx` renders this as a table sorted by `contribution` descending, with a bar per row. It must display `raw_value` — "Hamming distance 6" is what an engineer or a skeptical creator actually wants to see, not a normalized 0.81.

**Missing factors are dropped by the backend, not zeroed.** The UI must therefore never assume a fixed factor set, and must not imply a missing factor is a failing one. Render only what came back, and show a quiet "no media analysis run yet — [run deep analysis]" affordance when the heavy factors (`audio_fp`, `tmk_pdqf`, `videohash`, `ocr_text`, `transcript`) are absent.

### 4.3 Error and degradation states

| Backend condition | UI treatment |
|---|---|
| `job.status = partial` | Show results with a banner: which providers failed and why. Not an error. |
| `provider_run.state = rate_limited` | "TikTok search paused — SERP budget exhausted. Results may be incomplete." |
| `provider_run.state = skipped` | Explain *why* (provider disabled in settings, ineligible). |
| `classification = unknown` | Neutral badge + "we couldn't gather enough evidence" + retry/add-media affordance. |
| `400` on submit | Inline field error from the server's typed error, not a toast. |

---

## 5. Interfaces consumed

`web` calls only `api-discovery`. Full spec lives in that service's doc; the surface `web` uses:

```
POST   /api/analyses                     { url, project_id? }        -> 202 { job_id, status }
GET    /api/analyses/{job_id}                                        -> 200 { job, source_video, candidates[], provider_runs[] }
GET    /api/analyses                     ?project_id&status&cursor   -> 200 { items, next_cursor }
PATCH  /api/candidates/{id}              { review_status }           -> 200 candidate
POST   /api/candidates:manual            { url, job_id? }            -> 201 candidate
POST   /api/media/{candidate_id}:analyze { consent }                 -> 202 { status }
POST   /api/leads                        { candidate_id, notes? }    -> 201 lead
GET    /api/leads                        ?project_id&status          -> 200 { items }
PATCH  /api/leads/{id}                   { status?, notes? }         -> 200 lead
POST   /api/leads/{id}/drafts            { tone }                    -> 201 draft
PUT    /api/drafts/{id}                  { body }                    -> 200 draft
GET    /api/providers/status                                         -> 200 { youtube: {...}, serper: {...}, ... }
```

---

## 6. Configuration

| Variable | Purpose |
|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | Base URL of `api-discovery`. The only required var. |
| `NEXT_PUBLIC_POLL_MAX_SECONDS` | Give-up ceiling for polling (default 300). |

No secrets. No API keys. If a key ever needs to reach `web`, that is a design error — proxy it through `api-discovery`.

**Container sizing:** ~0.25 vCPU / 256–512 MB. Stateless horizontal replicas behind Caddy.

---

## 7. Testing

- **Component tests (Vitest + Testing Library):** `FactorBreakdown` renders every factor and sorts by contribution; `ClassificationBadge` renders `possible_*` distinctly from its confident counterpart; `CandidateCard` never renders a confidence score without factors present.
- **Polling tests:** terminal-state detection, backoff schedule, partial-result rendering, give-up ceiling.
- **Contract test (the important one):** a test that fetches the backend's OpenAPI schema and asserts `lib/types.ts` still matches it. This is the guard against the single most likely silent breakage in the system — `models.py` changing without `types.ts` following.
- **E2E (Playwright, later):** submit → poll → expand factors → save lead → generate draft, against a seeded backend.

---

## 8. Roadmap

| Milestone | `web` delivers |
|---|---|
| **1A (done)** | URL box, polling, fixture-backed candidate rendering. |
| **1B** | Point at the real persisted job lifecycle; render real job/provider states including `partial` and `rate_limited`. |
| **2** | Factor breakdown UI against real YouTube-derived scores. Evidence panel. |
| **2B** | Manual candidate entry; lead save/list. |
| **3** | Per-platform candidate grouping; provider status page; draft editor. |
| **4** | Deep-media trigger with consent flow; media-derived factor rows (audio/OCR/transcript). |
| **6** | Chrome extension companion (separate MV3 build, calls the same API). |
