# Service 2 — `backend`

> **Role:** everything that isn't the UI. It takes a YouTube URL, finds where that video lives on Facebook, Instagram, and TikTok, decides how sure it is about each finding, explains why, and turns the good ones into outreach drafts.
> **Runtime:** Python 3.12. One codebase, one Docker image, **three process entrypoints** (see §2).
> **Owns:** the REST API, the database schema, the job lifecycle, every outbound network call, all similarity computation, all scoring, and the deep media pipeline.
> **Talks to:** `web` (inbound HTTP), Postgres, Redis, MinIO/S3, and the outside internet (YouTube API, search engines, oEmbed endpoints).

---

## 1. What this service actually does, in plain language

A user pastes a YouTube URL. The backend has to answer: *"where else does this video live, and who posted it?"*

That breaks into three jobs, done in order:

1. **Understand the source video.** Ask YouTube's official API what this video is: title, channel, description, tags, publish date, duration, thumbnails. Try to get the transcript. This is the "reference copy" everything else gets compared against.

2. **Find candidates.** We cannot search Facebook, Instagram, or TikTok directly — none of them will let us (see §9). So we search *Google* for pages on those platforms, using clever queries built from the source video's title, channel name, and description. Every result is a **candidate**: a URL that *might* be the same video. Then we fetch a bit of metadata about each candidate URL so we have something to compare.

   > A candidate at this stage means nothing more than **"a page on TikTok mentions something about your video."** It is a lead, not an answer.

3. **Decide.** For each candidate, compare it against the source video across up to ten different signals — does the title match, does the thumbnail match, does the *audio* match — and produce two numbers: a **confidence score** ("how sure are we this is the same video?") and an **opportunity score** ("how worth contacting is this?"). Then classify it into one of six buckets, and record *exactly which evidence produced that answer*.

Step 2 **finds**. Step 3 **decides**. Keeping those two ideas separate in your head is the single most useful thing when reading this document — a search result is a guess, and only step 3 turns a guess into an answer.

### Why finding and deciding live in one service

They were split in earlier plans. They are together now because they share almost everything: the same database models, the same DTOs, the same config, the same job. Splitting them would mean either duplicating that core or building a shared library that couples two deploy cycles together — real cost, no benefit.

What actually needs isolating isn't *finding vs deciding*. It's **cheap work vs expensive work**. Searching Google and calling oEmbed is I/O-bound — the process spends its life waiting on HTTP responses, and Python's async handles hundreds of those concurrently on one core. Running FFmpeg and Whisper over a 20-minute video is CPU-bound and will eat a whole box. So the isolation happens **by queue**, not by service (§2).

---

## 2. The three processes

One image. Three entrypoints. They scale independently without being separate codebases.

| Process | Command | What it does | Sizing |
|---|---|---|---|
| **`api`** | `uvicorn app.main:app` | The REST boundary. Validates input, creates jobs, reads results back out, handles leads and drafts. Does **no** heavy work — it enqueues and returns. | ~0.5 vCPU / 512 MB–1 GB |
| **`worker`** | `arq app.workers.main.WorkerSettings` | The default queue. Runs the whole find-and-decide pipeline: YouTube metadata → search → hydration → scoring → classification. I/O-bound and fast (seconds to a minute). | ~1–2 vCPU / 2 GB |
| **`media-worker`** | `arq app.workers.media.WorkerSettings` | The `media` queue only, at **concurrency 1**. Runs FFmpeg, perceptual hashing, audio fingerprinting, OCR, and Whisper. Slow (minutes), CPU-hungry, user-triggered. | ~2–4 vCPU / 4–8 GB + scratch disk |

**Why `media-worker` is a separate process even though it's the same codebase:** if a Whisper transcription and an interactive analysis job shared a worker, the transcription would block the queue and every user would sit staring at a spinner. Separating the queue means the expensive work can never starve the fast work. Concurrency 1 means one media job at a time — it will use every core it can get, and running two at once just makes both slower.

**Why this is not premature microservices:** all three are the same image, the same dependencies, the same migrations. Splitting `media-worker` onto its own machine later (§12) is a `docker compose` change, not a rewrite.

---

## 3. Folder structure

```
apps/api/
├── requirements.txt
├── alembic.ini
├── Dockerfile                      # one image; CMD is overridden per process
├── alembic/
│   ├── env.py
│   └── versions/
│       └── 20260616_0001_initial_schema.py
│
├── app/
│   ├── config.py                   # every env var + every feature flag, in one place
│   ├── db.py                       # async SQLAlchemy engine + session factory
│   ├── database_models.py          # ORM models — the system of record
│   ├── models.py                   # Pydantic DTOs — the API contract (web/lib/types.ts mirrors this)
│   ├── enums.py                    # job_status, provider_state, classification, ...
│   │
│   ├── main.py                     # ── PROCESS 1: the API ──
│   ├── routers/
│   │   ├── analyses.py             # POST /api/analyses, GET /api/analyses/{id}
│   │   ├── candidates.py           # review actions, manual entry
│   │   ├── leads.py                # lead CRUD
│   │   ├── drafts.py               # outreach draft generation + editing
│   │   ├── media.py                # trigger deep analysis; check status; delete
│   │   ├── providers.py            # quota/budget status, provider on/off toggles
│   │   └── health.py               # liveness + readiness
│   │
│   ├── workers/
│   │   ├── main.py                 # ── PROCESS 2: default queue ──
│   │   ├── media.py                # ── PROCESS 3: media queue, concurrency 1 ──
│   │   └── tasks/
│   │       ├── analyze_url.py      # ★ THE MAIN JOB — orchestrates everything below
│   │       ├── hydrate_candidate.py# single-URL enrichment (manual entry, retries)
│   │       ├── score_candidates.py # scoring for a batch of candidates
│   │       ├── analyze_media.py    # the deep media pipeline entrypoint
│   │       └── purge_media.py      # scheduled retention cleanup
│   │
│   ├── ingest/                     # ── UNDERSTAND THE SOURCE VIDEO ──
│   │   ├── url_parser.py           # ★ turn any YouTube URL into an 11-char video ID
│   │   ├── youtube_meta.py         # videos.list + channels.list, with quota accounting
│   │   ├── youtube_transcript.py   # tiered: transcript-api -> yt-dlp -> give up
│   │   └── thumbnails.py           # download every resolution
│   │
│   ├── discovery/                  # ── FIND CANDIDATES ──
│   │   ├── source_signals.py       # ★ extract + cache what we'll search and compare with
│   │   ├── query_builder.py        # ★ build the per-platform search queries
│   │   ├── serp/
│   │   │   ├── base.py             # SerpBackend protocol
│   │   │   ├── serper.py
│   │   │   ├── brave.py
│   │   │   ├── searxng.py
│   │   │   └── rotation.py         # ★ budget-aware fallback chain
│   │   └── dedupe.py               # canonicalize + deduplicate candidate URLs
│   │
│   ├── platforms/                  # ── THE BLAST RADIUS: all ToS risk lives here ──
│   │   ├── base.py                 # PlatformAdapter protocol + compliance tier
│   │   ├── facebook.py
│   │   ├── instagram.py
│   │   ├── tiktok.py
│   │   └── hydration/
│   │       ├── oembed.py           # TikTok keyless; Meta token-gated; display-only
│   │       ├── html_fetch.py       # one GET, real UA, no session, no scrolling
│   │       └── ytdlp.py            # metadata-only, behind ENABLE_YTDLP, default OFF
│   │
│   ├── matching/                   # ── DECIDE: compare candidate vs source ──
│   │   ├── registry.py             # ★ which comparisons are POSSIBLE with the data we have
│   │   ├── text.py                 # MiniLM embeddings + TF-IDF shingles
│   │   ├── handle.py               # Jaro-Winkler, Levenshtein, Double Metaphone
│   │   ├── hashtags.py             # IDF-weighted Jaccard
│   │   ├── temporal.py             # publish-date proximity, duration relationship
│   │   ├── thumbnail.py            # imagehash pHash / dHash
│   │   ├── videohash.py            # aggregate 64-bit video hash comparison
│   │   ├── vpdq.py                 # clip / subsequence matching
│   │   ├── tmk.py                  # whole-video signature, two-phase cosine
│   │   ├── audio.py                # ★ local Chromaprint index lookup
│   │   ├── ocr.py                  # burned-in caption text matching
│   │   └── transcript.py           # embedding cosine + longest-common-subsequence
│   │
│   ├── scoring/                    # ── DECIDE: turn comparisons into numbers ──
│   │   ├── weights.py              # ★ versioned weight presets; SCORE_VERSION lives here
│   │   ├── confidence.py           # ★ the weighted combiner
│   │   ├── opportunity.py          # a DIFFERENT question, DIFFERENT factors
│   │   ├── classify.py             # ★ the six-way decision
│   │   └── explain.py              # serialize factors -> evidence_items + JSONB breakdown
│   │
│   ├── media/                      # ── THE EXPENSIVE PATH ──
│   │   ├── pipeline.py             # ★ the orchestrated run
│   │   ├── ffmpeg.py               # ffprobe, keyframes, PCM WAV, thumbnails
│   │   ├── hashing.py              # per-keyframe pHash, aggregate videohash
│   │   ├── signatures.py           # vPDQ + TMK+PDQF generation
│   │   ├── audio_fp.py             # fpcalc -> audio_fingerprints
│   │   ├── ocr.py                  # PaddleOCR on sampled frames
│   │   ├── transcribe.py           # faster-whisper (loaded ONLY in media-worker)
│   │   ├── storage.py              # MinIO/S3: tmp/{asset}/ -> processed/{asset}/
│   │   └── retention.py            # ★ temp always deleted; processed 7-day TTL
│   │
│   ├── drafts/
│   │   ├── renderer.py             # Jinja2, selected by (classification, tone)
│   │   └── templates/*.j2          # hedged language for `possible_*` is enforced here
│   │
│   ├── state/
│   │   ├── job_machine.py          # analysis_jobs transitions
│   │   ├── provider_machine.py     # ★ the nine provider states
│   │   └── reaper.py               # rescues jobs stuck in `running`
│   │
│   ├── ml/                         # local models — no paid AI APIs, ever
│   │   ├── embeddings.py           # all-MiniLM-L6-v2, loaded once at boot, kept warm
│   │   └── weights/                # MiniLM, PP-OCRv4, faster-whisper (pulled at build)
│   │
│   └── infra/
│       ├── ratelimit.py            # Redis token buckets
│       ├── budget.py               # per-job + per-day search/quota budgets
│       ├── cache.py                # Redis 24h source-signal cache
│       ├── http.py                 # shared httpx.AsyncClient, tenacity retries
│       └── logging.py              # structlog + a PII-scrubbing processor
│
└── tests/
    ├── test_url_parser.py          # ~30 URL shapes; idempotence property test
    ├── test_query_builder.py
    ├── test_serp_rotation.py       # budget exhaustion -> fallback chain
    ├── test_provider_machine.py    # transition truth table
    ├── test_adapters/              # per-platform contract tests, recorded payloads
    ├── test_confidence.py          # golden-file factor breakdowns; determinism
    ├── test_renormalization.py     # ★ missing signals are dropped, never zeroed
    ├── test_classify.py            # truth table over the six classifications
    ├── test_audio_index.py
    ├── test_media_pipeline.py
    ├── test_retention.py
    ├── test_analyze_url.py         # integration, real Redis (testcontainers)
    └── corpus/                     # ★ labeled repost / non-repost pairs
```

### Three structural rules

1. **`platforms/` is the blast radius.** Every legally-grey call to a social platform lives under it, behind an adapter that declares its compliance tier. Nothing outside `platforms/` and `discovery/serp/` may open a socket to the outside world. If you ever need to know "what could get us blocked", the answer is one directory.

2. **`matching/` and `scoring/` never touch the network.** They are pure functions of data already in Postgres and Redis. This is what makes them testable, deterministic, and cheap to re-run.

3. **`discovery/` produces candidates. `scoring/` produces answers.** A `candidates` row created by discovery always starts life as `classification = 'unknown'`. Only `scoring/` is allowed to change that column.

---

## 4. Understanding the source video

### 4.1 URL parsing (`ingest/url_parser.py`)

**What it does:** takes any YouTube URL a human might paste and extracts the 11-character video ID.

**Why it matters more than it looks.** YouTube's API charges you in "quota units," and you get 10,000 units per day with no way to buy more. Looking up a video by its ID (`videos.list`) costs **1 unit**. *Searching* for a video (`search.list`) costs **100 units**. If we searched instead of parsing, we'd manage ~100 videos a day. Because we parse, we manage ~5,000. This regex is the highest-leverage twenty lines in the codebase.

```python
VIDEO_ID_RE = re.compile(r"(?:v=|youtu\.be/|/shorts/|/embed/|/live/)([\w-]{11})")
ALLOWED_HOSTS = {"www.youtube.com", "youtube.com", "m.youtube.com",
                 "youtu.be", "music.youtube.com"}

def canonicalize(url: str) -> str:
    """Returns the 11-char video ID, or raises InvalidYouTubeURL."""
    u = urlparse(url)
    if u.netloc not in ALLOWED_HOSTS:
        raise InvalidYouTubeURL(url, reason="unsupported_host")
    m = VIDEO_ID_RE.search(url)
    if not m:
        raise InvalidYouTubeURL(url, reason="no_video_id")
    return m.group(1)
```

**Shapes it must handle:** `watch?v=`, `youtu.be/`, `/shorts/`, `/embed/`, `/live/`, `music.youtube.com`, timestamped links (`&t=90`), and links that carry a playlist ID alongside a video ID.

**Shapes it must reject, clearly:** a bare playlist URL (no video in it — tell the user that), a channel URL (same), a link to a private or deleted video (caught at step 4.2, returned as a typed 404 *before* a job is created, so the user doesn't watch a spinner for nothing).

**One redirect hop.** Shortened or obfuscated links get exactly one redirect follow, then re-parse. Not two — that's how you get used as an open redirect scanner.

**The client also parses this URL** (in `web/lib/youtube.ts`) purely for instant feedback on an obviously-broken paste. That parse is **not authoritative**. The server re-parses everything and its answer wins.

### 4.2 YouTube metadata (`ingest/youtube_meta.py`)

Two official API calls, two quota units total:

- `videos.list?part=snippet,contentDetails,statistics` → title, description, tags, publish date, duration, category, view/like/comment counts, and every thumbnail resolution. **1 unit.**
- `channels.list?part=snippet,statistics` → channel title, handle (`@name`), subscriber count. **1 unit.**

**Quota accounting is our problem, not Google's.** The API does not tell you how much quota you have left. So we keep our own counter in Redis, keyed by day (`quota:youtube:20260714`), increment it on every call, and alert at 80%. When it's exhausted, YouTube returns a 403 `quotaExceeded` — we mark the provider run `rate_limited` (not `failed`) and tell the user it'll work again tomorrow.

**Caching.** Metadata is cached by video ID for 24 hours. Re-analyzing the same video costs zero units.

**No OAuth needed.** These are public reads; a plain API key is enough.

### 4.3 Transcript (`ingest/youtube_transcript.py`)

A transcript is genuinely useful — it lets us compare what's *said* in the source against what's said in a candidate. But getting one is unreliable, so this is strictly **best-effort**. Three tiers, falling through:

1. **`youtube-transcript-api`** — unofficial, free, no key. Works from a home connection. **From a cloud host it frequently doesn't:** YouTube blocks most AWS/GCP/Azure/DigitalOcean IP ranges, and added a "PoToken" bot-detection layer in 2025. Expect `RequestBlocked` / `IpBlocked` in production.
2. **`yt-dlp --write-auto-subs --skip-download`** — same content, different route, same cloud-IP problem, plus it breaches YouTube's ToS. Behind a flag, default off.
3. **Give up.** Record `transcript_source = 'none'` and carry on. If the user later triggers deep media analysis, Whisper will produce one from the audio.

**A missing transcript is never a job failure.** It removes one signal from the scoring battery, and §7.3 explains why removing a signal doesn't hurt the candidate.

### 4.4 Thumbnails (`ingest/thumbnails.py`)

Download every resolution YouTube offers (`default`, `mqdefault`, `hqdefault`, `sddefault`, `maxresdefault`) from `i.ytimg.com`. `maxresdefault` 404s often — that's normal, walk down the ladder.

We keep **all** of them because a repost's thumbnail might be a crop or rescale of *any* of them, and when we compare later we take the best match across all resolutions.

### 4.5 Source signals (`discovery/source_signals.py`)

Everything above gets distilled, once, into a **source signal set** — the thing we search with *and* compare against:

| Signal | Used for |
|---|---|
| Title, cleaned (emoji/punctuation stripped) | search queries + text comparison |
| Content words (stopwords removed) | search queries |
| Noun-phrase chunks | search queries |
| Channel name + `@handle` + handle guesses | search queries + identity comparison |
| Most distinctive 5–8 word phrase from the description (TF-IDF) | the single best search query we have |
| Hashtag set, IDF-weighted | search queries + comparison |
| Title/description/transcript **embeddings** (MiniLM) | text comparison |
| Thumbnail **perceptual hashes** (all resolutions) | visual comparison |
| Publish date, duration | temporal comparison |

**Computed once, cached in Redis for 24 hours.** This matters a lot later: when a media job finishes twenty minutes after the original analysis and we need to re-score, the source signals are still warm. The re-score is nearly free.

**`build_source_signals()` reads the full yt-dlp `info` dict** — title, description, and tags — not just oEmbed's title-and-channel-only view ([Plan 08](../Plans/08-gemini-queries-and-matching.md)). Before this fix, `distinctive_phrase`/`noun_chunks`/`rare_hashtags` were declared fields that were **never actually populated**, so two of the six query slots in §5.2's battery always skipped, and the battery degenerated to just "exact title" + "bare handle guess."

---

## 5. Finding candidates

### 5.1 Why we can't just ask the platforms

This is the constraint that shapes the entire product. Every official API is a dead end for third-party discovery:

| Platform | The official option | Why it's useless to us |
|---|---|---|
| **Facebook** | Graph API | **There is no public keyword search.** Graph Search was killed in 2019 with no replacement. `/{page-id}/posts` needs a Page admin token — i.e. you can only read Pages you already own. |
| **Instagram** | Graph API | Hashtag search is capped at **30 unique hashtags per rolling 7 days per account**. Business Discovery only reaches Professional accounts. No general keyword search exists. Basic Display API was sunset in 2025. |
| **TikTok** | Display API | Returns **only the authenticated user's own videos**. It literally cannot look at anyone else's account. |
| **TikTok** | Research API | *Can* search public videos — but is restricted to approved academic and non-profit institutions and **explicitly prohibits commercial use**. (One research team reported it took 21 months to get access.) |
| **Meta** | Content Library | *Can* search public FB/IG content — but it's an academic clean-room with no data export. |

So: **we search Google instead.** Google has already crawled and indexed public TikTok, Instagram, and Facebook pages. We ask Google for them.

### 5.2 Query construction (`discovery/query_builder.py`)

A "dork" is a site-restricted search: `site:tiktok.com "the exact title of the video"`. We build a **ranked battery** of these — most precise query first — and stop as soon as we have good candidates.

```python
MAX_QUERIES_PER_PLATFORM = 6   # ~18 searches per job across three platforms

PLATFORM_DOMAINS = {
    "tiktok":    ["tiktok.com"],
    "instagram": ["instagram.com/reel", "instagram.com/p", "instagram.com"],
    "facebook":  ["facebook.com/watch", "facebook.com/reel", "facebook.com"],
}

def build_query_battery(sig: SourceSignals) -> dict[str, list[str]]:
    ranked = [
        f'"{sig.title_clean}" {sig.channel_name}',  # 1. most precise: exact title + who made it
        f'"{sig.distinctive_phrase}"',              # 2. the rarest phrase in the description
        *sig.handle_guesses[:2],                    # 3. @handle variants: spaces->_, +official/tv/yt
        f'"{sig.title_content_words}"',             # 4. title with stopwords removed
        *[f'"{c}"' for c in sig.noun_chunks],       # 5. noun-phrase chunks
        *sig.rare_hashtags[:2],                     # 6. rarest hashtags — never #fyp
    ]
    return {p: _dork(ranked, doms, cap=MAX_QUERIES_PER_PLATFORM)
            for p, doms in PLATFORM_DOMAINS.items()}
```

**Why ranked, and why we stop early.** Search calls cost money (§5.3) and we have very few of them. Query #1 — the exact title plus the channel name — finds a real repost far more often than query #6. If the first two queries already produced candidates that hydrated cleanly, burning the other four is waste.

**Why "never #fyp".** Every TikTok on earth is tagged `#fyp` and `#viral`. Searching for them returns noise. We rank hashtags by rarity (IDF) and only use the rare ones — a hashtag that appears on 400 videos is a signal; one that appears on 400 million is not.

**Why handle guessing works.** A creator called "Marcus Builds Things" on YouTube is very often `@marcusbuildsthings`, `@marcus_builds`, or `@marcusbuildsofficial` on TikTok. We generate those variants and search for them directly. It's a cheap way to find the creator's *own* accounts, which is half the product.

### 5.2a Optional Gemini-generated queries (`discovery/llm_queries.py`) — [Plan 08](../Plans/08-gemini-queries-and-matching.md)

An *optional enhancement* layered in front of `build_query_battery()` above, never a replacement path the pipeline can depend on:

- Calls Gemini (`gemini-2.5-flash-lite`, plain REST via `httpx`, no SDK) with the source video's title/description/tags and asks for a handful of natural search phrases, using `responseSchema` for structured JSON output.
- **`site:` scoping is applied by our code, never trusted to the model** — the model only ever returns bare search terms.
- **Every failure path returns `None`, never raises**: kill-switch off, no API key, HTTP error, 429 quota exhaustion, timeout, malformed JSON, or every suggested query sanitizing away to nothing. The caller falls back to `build_query_battery()` silently in every one of these cases — a Gemini outage must never fail a run.
- Results are cached in Redis, keyed on `model + prompt hash + platform + video_id`, so re-analyzing the same video costs zero additional Gemini quota.
- The matching/scoring path in §6–§7 remains **100% deterministic** — Gemini is never called there. This was an explicit owner decision: matching stays fast, free, and reproducible.

### 5.3 Search backends and the budget problem (`discovery/serp/rotation.py`)

**This is the tightest constraint in the system and the plan must be honest about it.**

| Backend | What you actually get | Role |
|---|---|---|
| **Serper** | 2,500 credits as a **one-time grant** — *not* monthly. Paid credits expire after 6 months. 1 credit per query (2 if you want >10 results). | Best quality (real Google results). **Hoard it.** |
| **Brave** | **The free tier was eliminated in February 2026.** You now get $5/month of credits ≈ 1,000 queries at $0.003–0.005 each, and overages bill with no cap. | Constrained secondary. Hard-cap it or it will bill you. |
| **SearXNG** (self-hosted) | Unlimited — you only pay for the server. Aggregates 70+ engines. | **The workhorse.** Quality varies, and upstream engines CAPTCHA datacenter IPs, so where you host it matters. |

**Do the arithmetic:** at ~18 searches per job, Serper's 2,500 one-time credits cover about **138 jobs**. Total. Forever. That is not a budget you can run a product on.

**So the policy is:** SearXNG carries the bulk of the volume. Serper is reserved for the single highest-value query per platform (query #1). Brave sits in between with a hard cap. A per-job budget lives in Redis and the chain falls through automatically:

```python
SEARCH_BACKENDS = ["serper", "brave", "searxng"]

async def serp(query: str, budget: Budget) -> list[str]:
    for backend in SEARCH_BACKENDS:
        if budget.exhausted(backend):
            continue                                  # skip, don't fail
        try:
            results = await CLIENTS[backend].search(query, num=10)
            budget.charge(backend, cost=1)
            return dedupe(r.url for r in results)
        except (QuotaError, RateLimited):
            budget.mark_exhausted(backend)            # remembered in Redis for the window
            continue
        except TransientError:
            await backoff()
            continue
    return []   # everything exhausted -> thin candidate set, and we SAY SO in provider_runs
```

Running out of search budget is **not an error**. It's a fact the user is entitled to know: "we found 3 candidates, but our TikTok search budget was exhausted — results may be incomplete." That's honest. Silently returning 3 results as if they were everything is not.

### 5.4 Hydration — turning a URL into something comparable (`platforms/hydration/`)

A search result gives us a URL and a snippet. That's not enough to compare against the source. **Hydration** means fetching a bit more about that specific URL: its title/caption, who posted it, its thumbnail, its duration.

Four rungs, walk down until one works:

1. **oEmbed** — the platform's *own* official "let me embed this" endpoint.
   - **TikTok:** `https://www.tiktok.com/oembed?url=...` is **keyless, free, no auth**, and reliable once you have a URL. This is the single best hydration path in the whole system.
   - **Meta (FB + IG):** `graph.facebook.com/v{ver}/oembed_video | oembed_post | instagram_oembed`, requiring an `{app-id}|{client-token}` token and a registered Meta app.
   - **Rule:** Meta's terms say oEmbed data is **display-only**. We may show it and compare against it; we may not repackage it as a data product.

2. **Single-URL HTML fetch** — one GET of the public page, with a real user-agent, no login, no session, no scrolling, no proxy pool. Parse the JSON blob the page embeds (TikTok's `__UNIVERSAL_DATA_FOR_REHYDRATION__`, Meta's inline JSON). **Medium ToS risk.** Fragile — TikTok's bot detection is machine-learning-based and this path breaks regularly.

3. **`yt-dlp --dump-json --skip-download`** — metadata only, never downloading. Behind `ENABLE_YTDLP`, **default off**, because it breaches platform ToS even for metadata. The TikTok extractor is currently the most breakage-prone of the three.

4. **Give up.** Keep the URL, mark `evidence_hints = 'thin'`. That candidate will be classified `unknown`. **This is a correct outcome, not a bug** — we found a URL, we couldn't learn enough about it to judge it, and we say exactly that.

### 5.5 The provider state machine (`state/provider_machine.py`)

Every outbound call gets a `provider_runs` row. Nine states, because "it failed" is not useful information:

```
pending ──► running ──┬──► succeeded     we got results
                      ├──► partial       some pages failed, but we have usable results
                      ├──► empty         the provider worked fine and found nothing  ← a real answer!
                      ├──► failed        broken ──► pending (retry, up to max_tries)
                      ├──► rate_limited  out of budget/quota ──► pending (after backoff)
                      ├──► skipped       disabled by a flag, or ineligible
                      └──► cancelled     the job was aborted
```

**The distinction that matters is `empty` vs `failed`.** "We searched Facebook and genuinely found nothing" and "our Facebook search broke" produce identical-looking empty result sets, and they mean completely opposite things to the user. Conflating them is how a product loses trust.

A heartbeat plus a reaper (`state/reaper.py`) sweeps rows stuck in `running` — a crashed worker must not leave a job hanging forever.

---

## 6. Deciding — the twelve signals

Now we have a source video and a pile of candidates. For each candidate we run **every comparison we have enough data for**, and each one produces a *factor*: a name, a raw value, a normalized 0–1 value, a weight, and a pointer to the evidence.

`matching/registry.py` decides which comparisons are possible. A candidate that only came back from oEmbed gets the cheap signals below. A candidate that went through the media pipeline gets all twelve.

### Shared text cleanup (`matching/textnorm.py`) — [Plan 08](../Plans/08-gemini-queries-and-matching.md)

Every text-based comparison below runs its inputs through `normalize_for_match()` first: strip emoji, URLs, `@mentions`, `#hashtags`, and platform boilerplate ("Official Video", "4K Remaster", "Subscribe for more", …). Two captions that mean the same thing but are decorated differently — `"Rick Astley - Never Gonna Give You Up (Official Video) (4K Remaster)"` vs. a TikTok caption that's just the song title — need to compare as if that boilerplate never existed, or the comparison measures decoration instead of content.

### The cheap signals (always available — the URL path)

**1. Text similarity** (`matching/text.py`)
We turn the source title and the candidate caption (cleaned by `textnorm.py` above) into vectors using `sentence-transformers/all-MiniLM-L6-v2` — a small, fast, local model (384 dimensions, ~22.7M parameters, ~80 MB on disk, roughly 14,000 sentences/second on a plain CPU). Then we take the cosine similarity of those vectors. Two unrelated pieces of text sit near 0; **≥0.6 is meaningful, ≥0.8 is strong.**

*Why embeddings and not just string matching:* a reposter rarely copies the title verbatim. They rewrite it, translate it, or add "😱 YOU WON'T BELIEVE". An embedding captures *meaning*, so "man builds cabin in the woods" still matches "guy builds a log cabin alone". We also run a TF-IDF shingle overlap alongside it, because embeddings are bad at noticing that an exact rare phrase appears in both.

*Where it fails:* a fully rewritten or machine-translated caption drops the cosine. Other factors carry it.

**2. Handle / creator name similarity** (`matching/handle.py`)
Three different string metrics, because handles get mangled in three different ways:
- **Jaro-Winkler** catches transpositions and shared prefixes — `@creatorname` vs `@creator.name`.
- **Levenshtein ratio** catches insertions and deletions — `@marcusbuilds` vs `@marcusbuild`.
- **Double Metaphone** catches things that *sound* the same but are spelled differently — `@caitlyn` vs `@katelynn`.

*Where it fails:* generic names collide constantly. There are a thousand accounts called `@dailyclips`. That is exactly why this factor carries a **low weight (0.05)** — it's corroborating evidence, never decisive on its own.

**3. Hashtag overlap** (`matching/hashtags.py`)
Jaccard similarity over the two hashtag sets — but **IDF-weighted**, so common tags count for almost nothing. Sharing `#fyp` tells you nothing. Sharing `#hokkaidosnowfestival2026` tells you a great deal.

**4. Temporal signals** (`matching/temporal.py`)
Two checks:
- **Publish date.** A genuine repost happens *at or after* the source video. Small negative deltas are fine (creators cross-post within hours, and timezones lie). A *large* negative delta — the "repost" predates the source by a month — is strong evidence this is not a repost of this video at all.
- **Duration.** Within ±2 seconds means "the whole video." Platform re-encodes routinely trim a second, so the tolerance absorbs that. If the candidate is much *shorter* than the source, it's likely a **clip** — which is still a finding, just a different one, and signal #7 is what confirms it.

**5. Thumbnail perceptual hash** (`matching/thumbnail.py`)
`imagehash.phash` — a DCT-based hash that keeps only the low-frequency 8×8 block of an image and produces a 64-bit fingerprint. The point of "perceptual" is that it survives things that change the bytes but not the *look*: re-compression, resizing, small overlays. We compare the candidate's thumbnail against **every** source resolution and take the best (minimum) Hamming distance.

**≤10 is a strong match. ≤14 is plausible. >20 is unrelated.**

*Where it fails:* platforms slap a play button on thumbnails, and they crop to different aspect ratios. Taking the min across resolutions absorbs most of that. And pHash does throw occasional false positives on unrelated images — which is why a lone thumbnail match can never produce high confidence on its own (§7.4).

**6. TikTok sound/music match** (`matching/sound.py`) — [Plan 08](../Plans/08-gemini-queries-and-matching.md)
TikTok exposes the sound/music track attached to a clip (the `♬ <track name>` line in its oEmbed embed HTML). We compare that name against the source video's title and channel via token containment. This was already being fetched to help rank candidates before download, then discarded before scoring ever saw it — it's now threaded through to `hydrated_metadata` and counted.

*Why it matters:* a very common repost pattern rewrites the caption entirely but keeps the original audio (or the platform auto-attaches the original creator's audio track). The sound name survives when the caption doesn't.

*Where it fails:* TikTok's own placeholder, `"original sound - <username>"`, means "this creator's own audio" and says nothing about the source — we detect and skip it (`None`, not a fake zero) rather than let it dilute the score.

**7. Entity/keyword overlap** (`matching/entities.py`) — [Plan 08](../Plans/08-gemini-queries-and-matching.md)
Proper nouns and distinctive numbers — player names, team names, event names, scorelines, years — extracted from source and candidate text (regex-based capitalized-run + numeric-token detection, no NLP model) and compared by **containment with damping**, not plain Jaccard: TikTok captions are much shorter than YouTube titles, so plain Jaccard unfairly punishes a short caption for not repeating everything in a long title. The damping also means a *single* shared entity (e.g. just "Portugal") earns only partial credit — one coincidental name match is not strong evidence on its own (enforced structurally in §7.4's classification guardrail, not just by weight).

*Why it matters:* sports/news clips are exactly the case where the wording is rewritten every time but the specific facts (who, what score, what year) aren't.

### The expensive signals (media path only)

These only exist after a user triggers deep media analysis (§8). They're vastly more reliable and they dominate the score when present.

**8. Frame-sequence / videohash** (`matching/videohash.py`)
We pull one frame per second, arrange them into a collage, and compute a single 64-bit wavelet hash of the whole thing. It is **robust to** resizing, re-encoding, watermarks being added or removed, stabilization, color shifts, frame-rate changes, aspect-ratio changes, cropping, and black bars — i.e. everything a lazy reposter does.

It is **not robust to** the video being reversed, or rotated more than 10°. That's a documented limitation, not a bug we can fix — which is precisely why we never rely on a single signal.

**9. vPDQ and TMK+PDQF** (`matching/vpdq.py`, `matching/tmk.py`)
Both are Meta's open-source video-matching tools (BSD-licensed, in `facebook/ThreatExchange`, released 2019). They answer **two different questions**:

- **TMK+PDQF** → *"was my whole video re-uploaded?"* It produces a fixed 256 KB signature for an entire video. Matching is two-phase: a fast cosine on a ~1 KB level-1 feature filters the field, then a precise cosine on the 256 KB level-2 feature confirms. **Match threshold: 0.7.** It's optimized for videos of the same length.
- **vPDQ** → *"is my video buried inside theirs?"* It hashes each frame individually and matches on the *fraction of frames shared*. This is what catches a reaction video, a compilation, or a 15-second clip lifted from a 10-minute upload — cases TMK will miss entirely because the durations don't line up.

**10. Audio fingerprinting** (`matching/audio.py`) — **the strongest signal we have**
We run Chromaprint (`fpcalc`) over the extracted audio to get an acoustic fingerprint, then look it up in **our own local Postgres index**. No AcoustID. No MusicBrainz. No external service, no API key, no per-lookup cost.

*Why it's the strongest:* audio is extraordinarily distinctive and survives almost every visual edit. Crop it, watermark it, re-encode it, letterbox it, add a border — the soundtrack is untouched and the fingerprint still matches. TikTok reposts in particular almost always keep the original audio. That's why it carries the **highest weight (0.30)**.

*Where it fails:* a reposter who replaces or talks over the audio. Then the fingerprint diverges and the visual signals carry the decision. Again: never one signal.

**11. OCR frame-text** (`matching/ocr.py`)
PaddleOCR (PP-OCRv4 mobile — ~17 MB, 80+ languages, millisecond CPU inference) reads text burned into the frames. This catches the very common repost pattern where someone adds their own subtitles, a watermark, or a channel logo. We store spans as `{text, bbox, t_start, t_end}` and compare them against the source's on-screen text and the candidate's caption.

*Chosen over Tesseract* because social video text is stylized, multilingual, and heavily compressed, and PaddleOCR handles that much better while staying CPU-friendly.

**12. Transcript similarity** (`matching/transcript.py`)
faster-whisper (a CTranslate2 reimplementation — "up to 4× faster than openai/whisper for the same accuracy while using less memory") transcribes the audio. We compare transcripts two ways: embedding cosine (do they *mean* the same thing) and longest-common-subsequence over normalized tokens (do they contain the same *words in the same order*).

*Where it fails:* music-only videos have no speech. The factor is simply **dropped** — see §7.3.

---

## 7. Scoring

### 7.1 Confidence — "is this the same video?" (`scoring/confidence.py`)

**Current version: `v3.0`** ([Plan 08](../Plans/08-gemini-queries-and-matching.md)). `v2.0` stays frozen in `scoring/weights.py::WEIGHT_PRESETS["v2.0"]` forever — a lead scored under it must still reproduce that exact score. Retuning always adds a new preset; it never edits an old one.

```python
# scoring/weights.py — the single source of truth for every version's weights
WEIGHT_PRESETS = {
    "v2.0": { "audio_fp": 0.30, "tmk_pdqf": 0.25, "videohash": 0.15, "thumb_phash": 0.10,
              "title_cos": 0.08, "handle_jw": 0.05, "duration": 0.04, "recency": 0.03,
              "description_cos": 0.0, "hashtag_jaccard": 0.0 },   # computed, never weighted
    "v3.0": { "audio_fp": 0.30, "tmk_pdqf": 0.25, "videohash": 0.15,
              "sound_match": 0.12, "entity_overlap": 0.10, "thumb_phash": 0.10,
              "title_cos": 0.08, "description_cos": 0.05, "handle_jw": 0.05,
              "hashtag_jaccard": 0.04, "duration": 0.03, "recency": 0.02 },
}

# scoring/confidence.py
SCORE_VERSION = "v3.0"
_W = WEIGHT_PRESETS[SCORE_VERSION]

def match_confidence(ev: Evidence) -> Score:
    factors = []
    def add(name: str, normalized: float | None) -> None:
        if normalized is not None and name in _W:
            factors.append((name, normalized, _W[name]))

    add("audio_fp",        1.0 if ev.audio_fp_match else None)
    add("tmk_pdqf",        clamp01(ev.tmk_cosine) if ev.tmk_cosine is not None else None)
    add("videohash",       1 - ev.videohash_hamming / 64 if ev.videohash_hamming is not None else None)
    add("sound_match",     ev.sound_match)
    add("entity_overlap",  ev.entity_overlap)
    add("thumb_phash",     1 - min(ev.thumb_hamming, 32)/32 if ev.thumb_hamming is not None else None)
    add("title_cos",       ev.title_cosine)
    add("description_cos", ev.description_cosine)
    add("handle_jw",       ev.handle_jw)
    add("hashtag_jaccard", ev.hashtag_jaccard)
    add("duration",        duration_score(ev.dur_delta))
    add("recency",         temporal_score(ev.date_delta))

    # ★ divide by the weights that are ACTUALLY PRESENT
    total_w = sum(w for _, _, w in factors)
    value = round(100 * sum(v * w for _, v, w in factors) / total_w)
    return Score(value=value, factors=factors, score_version=SCORE_VERSION)
```

Reading `confidence.py`'s weights *from* `weights.py` (via `_W`, looked up by name) rather than duplicating the numbers is deliberate — the two files disagreeing silently was a real risk the plan called out, and this makes it structurally impossible.

Read the weights as a statement of belief: an audio fingerprint match is worth roughly six times a matching handle, because it is six times harder to fake by coincidence. `sound_match` and `entity_overlap` sit above `thumb_phash` in `v3.0` because they're each harder to fake than a thumbnail crop, but still far short of the media-path signals.

### 7.2 Opportunity — "is this worth acting on?" (`scoring/opportunity.py`)

**A completely different question with completely different inputs.** Confidence says "this really is your video on TikTok." Opportunity says "and here's why you should care."

| Factor | What it means |
|---|---|
| **Distribution gap** | Does the creator have *no* official account on this platform? That gap is the entire product thesis — a repost thriving on a platform where you don't exist is the highest-value lead there is. |
| **Repost engagement** | Views and likes, normalized per platform. A repost with 2M views matters more than one with 200. |
| **Contactability** | Is there a reachable handle, a bio link, an open DM? An unreachable lead is worth nothing. |
| **Recency** | A repost from last week is actionable. One from 2023 is history. |
| **Platform priority** | Configurable per campaign — a given creator may care about TikTok far more than Facebook. |

**Never blend confidence and opportunity into one number.** A 95-confidence repost on a dead account with 40 views is a *certain* finding of *no value*. Averaging those into "67" destroys both pieces of information.

### 7.3 The rule that makes all of this honest

> **Missing signals are dropped, never zeroed. The denominator renormalizes.**

Say a candidate came back from TikTok's oEmbed with a title, a handle, and a thumbnail — but nobody ran deep media analysis on it, so there's no audio fingerprint and no video hash.

If we scored the missing factors as **zero**, this candidate would score terribly — and we would be telling the user "this is not your video," when what we actually mean is **"we didn't look."** Those are completely different claims, and conflating them makes the entire product a liar.

So instead we divide by the weights that are *present*. A candidate with only text and thumbnail evidence gets scored fairly *on text and thumbnail evidence*. What drops is not the score but the **certainty** — and certainty is expressed where it belongs: in the classification (`possible_repost` rather than `repost`) and in the visible fact that the heavy factors are absent from the breakdown.

`tests/test_renormalization.py` guards this. It is the most important unit test in the service.

### 7.4 Classification (`scoring/classify.py`)

| Confidence | Evidence predicate | Result |
|---|---|---|
| ≥ 85 | (audio match **OR** `tmk_cosine` ≥ 0.7 **OR** `videohash_hamming` ≤ 8) **AND** the handle matches a known official account | `official` |
| ≥ 85 | Strong same-video evidence, handle is **not** official | `repost` |
| 65–84 | Same-video evidence, but from a **single** signal; handle looks official-ish | `possible_official` |
| 65–84 | Same-video evidence, single signal; handle is third-party | `possible_repost` |
| 40–64 | Weak/partial — title and thumbnail only, no media confirmation | `possible_repost` |
| < 40 | No meaningful same-video evidence | `unrelated` |
| — | Hydration was thin; we cannot compute | `unknown` |

**Two rules worth stating loudly:**

- **A verification badge does not make an account official.** Plenty of verified accounts are aggregators who repost other people's work for a living. "Official" means *this handle belongs to the creator* — matched against the YouTube channel handle and any accounts the user has confirmed. Never against a blue check.

- **A lone thumbnail match can never exceed `possible_repost`.** pHash produces occasional false positives on genuinely unrelated images. High confidence requires a *corroborating* signal. The same guardrail covers a **lone entity-overlap match** as of `v3.0` ([Plan 08](../Plans/08-gemini-queries-and-matching.md)) — a single shared proper noun (e.g. just "Portugal") is a coincidence people encounter constantly, not proof; it needs another signal alongside it to reach `repost`.

**`unknown` is a first-class answer, not a failure.** It means "we found this URL and honestly could not tell." Saying that is far more valuable than guessing.

### 7.5 Explainability (`scoring/explain.py`)

Every score is persisted with its full working:

```json
{ "value": 87, "score_version": "v3.0", "factors": [
  { "name": "audio_fp",    "raw_value": true, "normalized_value": 1.00, "weight": 0.30, "contribution": 41.1, "evidence_ref": "ev_01H..." },
  { "name": "thumb_phash", "raw_value": 6,    "normalized_value": 0.81, "weight": 0.10, "contribution": 11.1, "evidence_ref": "ev_01H..." },
  { "name": "title_cos",   "raw_value": 0.74, "normalized_value": 0.74, "weight": 0.08, "contribution":  8.1, "evidence_ref": "ev_01H..." }
]}
```

`raw_value` is there deliberately. "Hamming distance 6" is what a skeptical engineer — or a skeptical creator — actually wants to see. A normalized 0.81 is not auditable; a Hamming distance is.

**`score_version` is never mutated.** If we retune the weights, we write a *new* row under a new version and keep the old one. A lead saved six months ago must still reproduce the score it was saved with.

---

## 8. The deep media pipeline (`media/`)

**When it runs:** only when the user explicitly asks, on a specific candidate, **with consent recorded**. Never automatically — it's slow, expensive, and it downloads video.

**Where it runs:** the `media` queue, on the `media-worker` process, at concurrency 1.

```
1. DOWNLOAD    fetch bytes to tmp/{asset}/          (size-capped, default 500 MB)
2. PROBE       ffprobe -> container, codec, duration, resolution
3. EXTRACT     ffmpeg -vf fps=1                -> one keyframe per second
               ffmpeg -ac 1 -ar 16000 -f s16le -> 16 kHz mono PCM WAV (what Whisper wants)
               thumbnails at N% marks
4. HASH        pHash every keyframe -> a sequence; then the aggregate 64-bit videohash
5. SIGNATURES  vPDQ  (variable length — finds clips)
               TMK+PDQF (fixed 256 KB — finds whole-video re-uploads)
6. AUDIO       fpcalc -> Chromaprint fingerprint -> INSERT into audio_fingerprints
7. OCR         PaddleOCR on sampled frames -> {text, bbox, t_start, t_end}
8. TRANSCRIBE  faster-whisper (loaded lazily, and ONLY in this process)
9. PERSIST     write media_assets + evidence_items -> RE-SCORE the affected candidates
   CLEANUP     tmp/{asset}/ deleted immediately — on success AND on failure
```

**The re-score at step 9 is cheap** because the source signals are still sitting in Redis from the original job (§4.5). We reuse them and just add the new heavy factors. The candidate's confidence typically jumps from a hedged `possible_repost` in the sixties to a confident `repost` in the nineties — and the UI can now show *audio fingerprint matched* as the reason.

### The audio index — the strongest signal, entirely local

A Chromaprint fingerprint is an array of 32-bit integers, roughly one integer per 0.12 seconds of audio. We store them ourselves and search them ourselves. **No AcoustID, no MusicBrainz, no network call, no API key.**

Searching them naively would mean comparing a long integer array against every row — far too slow. So lookup is a three-stage funnel, each stage cheap and each one throwing away most of the field:

```
1. DURATION GATE      WHERE duration_seconds BETWEEN d-2 AND d+2     -- plain btree; kills ~99%
2. SIMHASH PREFILTER  ORDER BY hamming(fp_simhash, :q)               -- 64-bit SimHash of the array
3. EXACT COMPARE      offset-tolerant bit-error-rate, in Python      -- only on the few survivors
```

```sql
CREATE TABLE audio_fingerprints (
    id                BIGSERIAL PRIMARY KEY,
    source_video_id   BIGINT REFERENCES source_videos(id) ON DELETE CASCADE,
    media_asset_id    BIGINT REFERENCES media_assets(id)  ON DELETE CASCADE,
    duration_seconds  REAL        NOT NULL,   -- gate by length FIRST — it's the cheapest filter
    fpcalc_version    TEXT        NOT NULL,
    fingerprint_raw   INTEGER[]   NOT NULL,   -- signed ints (fpcalc -signed)
    fingerprint_b64   TEXT        NOT NULL,   -- compressed form, for compact storage
    fp_simhash        BIGINT,                 -- 64-bit locality key for the coarse prefilter
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_audio_fp_duration ON audio_fingerprints (duration_seconds);
CREATE INDEX idx_audio_fp_simhash  ON audio_fingerprints (fp_simhash);
CREATE INDEX idx_audio_fp_source   ON audio_fingerprints (source_video_id);
```

*Licensing:* Chromaprint's own source is MIT, but as distributed with FFmpeg it should be treated as **LGPL 2.1**. `fpcalc` needs FFmpeg, which the image already carries.

*If we later want embedding similarity search, add a **pgvector** column (`vector(384)` for MiniLM) with an HNSW index — but embeddings belong with their entity, not in this table. The audio index stays self-contained.*

### Consent and retention (`media/retention.py`)

- **Processing refuses to start without a stored consent record.** Not a warning — a hard stop. `media_assets.consent` is `NOT NULL`.
- **Temp files are deleted immediately after processing — on success *and* on failure.** Non-negotiable. A crashed job must not leave someone's video on disk.
- **Processed artifacts** (hashes, WAV, keyframes) default to a **7-day TTL**, then a scheduled purge job removes them.
- **User-triggered deletion** is available at any time via `DELETE /api/media/{id}`.

Deep analysis of a *source* video runs only on the user's attestation that it's theirs. Analysis of a *candidate* downloads only what's needed to hash it, and is purged on the same schedule.

---

## 9. Compliance posture

Every outbound call is confined to `platforms/` and `discovery/serp/`, and every adapter declares a compliance tier that `config.py` can switch off.

| Technique | Risk | Rule |
|---|---|---|
| Search-engine dorking | **LOW** | Querying a public search index. Standard practice. Default on. |
| oEmbed (TikTok keyless, Meta token-gated) | **LOW** | **Display-only** under Meta's terms. Default on. |
| Single-URL HTML fetch of a public page | **MEDIUM** | One GET, real UA, no session, no scrolling, no proxy pool. Behind a flag. |
| `yt-dlp` metadata-only | **MEDIUM / ToS breach** | `ENABLE_YTDLP`, **default off**. Metadata only. Never to download content the user has no rights to. |
| Playwright + residential proxies | **HIGH** | **Not built.** Documented as a future option only. |

**Hard bans, asserted by a test:**
- No login bypass. No CAPTCHA bypass. No DRM bypass.
- No cookie or session theft.
- **No Instagrapi** or any session-hijacking library. It logs in with a real account, risks that account being banned, and is a clear ToS violation. `ENABLE_INSTAGRAPI` exists purely so a test can assert it is `False`.

**On yt-dlp's legal standing** (so nobody re-litigates it): the RIAA filed a DMCA §1201 takedown against youtube-dl in October 2020; the EFF intervened and GitHub reinstated the repository within weeks, simultaneously establishing a $1M developer defense fund. The tool survived and ships in mainstream Linux distributions. It is nonetheless a **ToS breach**, which is why it is off by default and metadata-only.

**Privacy:** public profile data is still regulated under GDPR/CCPA. Document the lawful basis (legitimate interest, for creator outreach), the purpose, and the retention period. Provide deletion on request. Scrub PII from logs via a structlog processor.

---

## 10. REST API

All paths under `/api`. JSON. Auth is staged: **Stage A** none (single-user local) → **Stage B** hashed API key → **Stage C** OIDC.

**Analyses**
- `POST /api/analyses` — `{ url, project_id? }` → `202 { job_id, status: "queued" }` · `400` invalid URL · `404` private/deleted video
- `GET /api/analyses/{job_id}` → `200 { job, source_video, candidates[], provider_runs[] }` · `404`
- `GET /api/analyses` — `?project_id&status&limit&cursor` → `200 { items, next_cursor }`

**Candidates**
- `GET /api/analyses/{job_id}/candidates` → `200 { items }`
- `PATCH /api/candidates/{id}` — `{ review_status: "accepted"|"rejected"|"pending" }` → `200 candidate`
- `POST /api/candidates:manual` — `{ url, job_id?, project_id? }` → `201 candidate`
- `POST /api/candidates/{id}:rescore` → `202` (re-run scoring, e.g. after a weight change)

**Leads**
- `POST /api/leads` — `{ candidate_id, project_id, notes? }` → `201 lead` · `409` duplicate
- `GET /api/leads` — `?project_id&status&limit&cursor` → `200 { items, next_cursor }`
- `PATCH /api/leads/{id}` — `{ status?, notes? }` → `200 lead`
- `DELETE /api/leads/{id}` → `204`

**Drafts**
- `POST /api/leads/{id}/drafts` — `{ tone: "formal"|"friendly"|"brief" }` → `201 draft`
- `GET /api/leads/{id}/drafts` → `200 { items }`
- `PUT /api/drafts/{id}` — `{ body }` → `200 draft`

**Media**
- `POST /api/media/{candidate_id}:analyze` — `{ consent }` → `202 { status: "queued" }` · `400` without consent
- `GET /api/media/{id}` → `200 media_asset`
- `DELETE /api/media/{id}` → `204`

**Providers / health**
- `GET /api/providers/status` → `200 { youtube: {quota_used, quota_limit}, serper: {credits_left}, brave: {...}, searxng: {...} }`
- `PATCH /api/providers/config` — `{ provider, enabled }` → `200`
- `GET /api/health` → `200` · `GET /api/ready` → `200|503` (checks Postgres + Redis)

---

## 11. The main job, end to end (`workers/tasks/analyze_url.py`)

```
 1. job -> running; create provider_runs for youtube / facebook / instagram / tiktok
 2. YouTube: videos.list + channels.list (2 quota units) -> source_videos, raw_observations
 3. Download every thumbnail resolution -> object storage
 4. Transcript: transcript-api -> yt-dlp -> none  (record transcript_source either way)
 5. Compute source signals (embeddings, pHashes, TF-IDF phrase, hashtags) -> cache in Redis, 24h
    ┌──── steps 6-8 run CONCURRENTLY, three platforms at once ─────┐
 6. Build the query battery per platform
 7. Search (Serper -> Brave -> SearXNG), collect + dedupe candidate URLs
 8. Hydrate each URL (oEmbed -> HTML -> yt-dlp -> thin)
    └───────────────────────────────────────────────────────────────┘
 9. Write candidates + raw_observations; close out provider_runs
10. Score every candidate: run applicable comparisons -> confidence, opportunity, classification
11. Write evidence_items, match_scores, opportunity_scores; job -> succeeded | partial
    ── later, only if the user asks ──
12. media queue: FFmpeg -> hashes -> signatures -> audio fp -> OCR -> Whisper
13. Re-score affected candidates with the heavy evidence (source signals still cached)
```

**Idempotency.** Every write is an upsert (`INSERT ... ON CONFLICT DO NOTHING`). arq re-runs a job if the worker crashed mid-flight, so the job must be safe to run twice. Enqueue is idempotent too, via `_job_id=f"analysis:{job_id}"`.

**Retries.** Exponential backoff up to `max_tries`. A job that exhausts its retries lands in a dead-letter set and is marked `failed` with a structured `error` JSONB.

> **Migration note (Milestone 1B):** [requirements.txt](../../apps/api/requirements.txt) currently pins **`rq==2.9.1`**, and the runtime still uses the in-process daemon thread in [runner.py](../../apps/api/app/runner.py). Both are replaced by **arq**. arq is async-native and Redis-only, so it shares the FastAPI event loop and the same `httpx` connection pools. RQ is synchronous and forking; Celery wants its own broker, result backend, Beat scheduler, and Flower dashboard. Our work is I/O-bound HTTP fan-out, which is exactly what arq is built for.

---

## 12. Data model

> **Revised in [Docs/Plans/07](../Plans/07-db-persistence-and-scoring.md).** The
> original design front-loaded the *entire* fifteen-table schema (accounts,
> outreach, deep-media fingerprints) before any of it was wired up, which made
> the live database hard to read — mostly-empty tables, and scores split across
> three tables you had to hand-join to answer "which video scored what". The
> schema below is the **cleaned-up, actually-built** version: seven
> self-explanatory tables, with confidence/opportunity folded onto the
> candidate row. The deferred tables (`users`, `projects`, `audit_events`,
> `leads`, `outreach_drafts`, `audio_fingerprints`) and the deep-media columns
> (`ffprobe`, `videohash`, `vpdq`, `tmk`, `ocr_spans`, `transcript`, …) are
> **re-added by the phase that first needs them**, not carried as dead weight.

Seven tables, in pipeline order:

```sql
CREATE TABLE youtube_videos (                  -- the source video being protected
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  platform_video_id text NOT NULL,             -- YouTube's own id (e.g. dQw4w9WgXcQ)
  canonical_url text NOT NULL,
  title text, description text,
  channel_id text, channel_title text, channel_handle text,
  duration_seconds int, published_at timestamptz,
  tags jsonb, stats jsonb, thumbnails jsonb,   -- stats = view/like/comment counts
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (platform_video_id)
);

CREATE TABLE analysis_runs (                   -- one row per run; the tracking id everything links to
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  youtube_video_id uuid REFERENCES youtube_videos(id) ON DELETE CASCADE,
  status text NOT NULL DEFAULT 'running',      -- running|succeeded|partial|failed
  attempt int NOT NULL DEFAULT 0, error jsonb,
  started_at timestamptz, finished_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_analysis_runs_status ON analysis_runs(status);

CREATE TABLE searches (                        -- ★ one row per INDIVIDUAL query (§5.5 nine states)
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  analysis_run_id uuid REFERENCES analysis_runs(id) ON DELETE CASCADE,
  platform text NOT NULL,                      -- tiktok|instagram|facebook
  provider text NOT NULL,                      -- searxng|serper|brave
  query text NOT NULL,                         -- the exact text sent to the search backend
  query_rank int,                              -- position in the most-precise-first battery
  query_source text,                           -- title+channel|handle_guess|title_only|...
  state text NOT NULL DEFAULT 'running',       -- pending|running|succeeded|empty|failed|...
  result_count int,                            -- hits THIS query returned, error jsonb,
  started_at timestamptz, finished_at timestamptz
);
CREATE INDEX ix_searches_run ON searches(analysis_run_id);

CREATE TABLE search_results (                  -- ★ every result a search returned, verbatim (audit trail)
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  search_id uuid REFERENCES searches(id) ON DELETE CASCADE,
  platform text NOT NULL, result_url text,
  canonical_url text,                          -- ★ matches dedupe.canonicalize_url — a direct join
                                               --   key against candidate_videos.video_url, so "how
                                               --   many videos did this search lead to" is a plain
                                               --   join, not a fuzzy string match
  payload jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_search_results_canonical_url ON search_results(canonical_url);

CREATE TABLE candidate_videos (                -- a possible repost + its verdict AND its scores (folded)
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  analysis_run_id uuid REFERENCES analysis_runs(id) ON DELETE CASCADE,
  youtube_video_id uuid REFERENCES youtube_videos(id),
  platform text NOT NULL, video_url text, handle text,
  hydration_source text,                       -- ytdlp|oembed|html_fetch|none
  hydration_thin boolean NOT NULL DEFAULT false,
  hydrated_metadata jsonb,
  classification text NOT NULL DEFAULT 'unknown',
  classification_reason jsonb,
  confidence int, confidence_factors jsonb,    -- "is it the same video?" 0-100 + breakdown
  opportunity int, opportunity_factors jsonb,  -- "worth acting on?" 0-100 + breakdown (never merged)
  score_version text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (analysis_run_id, video_url)          -- idempotent re-processing of the same (run, url)
);
CREATE INDEX ix_candidate_videos_run ON candidate_videos(analysis_run_id);

CREATE TABLE downloaded_videos (               -- the actual video file we pulled to object storage
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  candidate_video_id uuid REFERENCES candidate_videos(id) ON DELETE CASCADE,
  youtube_video_id uuid REFERENCES youtube_videos(id) ON DELETE CASCADE,  -- set for source downloads
  storage_key text, content_sha256 text,       -- content_sha256 = the content key (dedup)
  source_url text, size_bytes bigint,
  status text NOT NULL DEFAULT 'succeeded',
  retain_until timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_downloaded_videos_sha256 ON downloaded_videos(content_sha256);

CREATE TABLE match_signals (                   -- ★ one row per comparison behind a candidate's confidence
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  candidate_video_id uuid REFERENCES candidate_videos(id) ON DELETE CASCADE,
  signal text NOT NULL,                        -- title_cos|description_cos|handle_jw|hashtag_jaccard|
                                               -- duration|recency|thumb_phash|videohash|vpdq|tmk_pdqf|audio_fp|...
  value jsonb NOT NULL,                        -- raw value(s): {"raw": 0.9}, {"raw_hamming": 6}, ...
  strength numeric,                            -- normalized 0-1
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_match_signals_candidate ON match_signals(candidate_video_id);
```

**What changed from the original fifteen-table design (all in [Docs/Plans/07](../Plans/07-db-persistence-and-scoring.md)):**
- Self-explanatory renames: `source_videos`→`youtube_videos`, `analysis_jobs`→`analysis_runs`, `provider_runs`→`searches`, `raw_observations`→`search_results`, `candidates`→`candidate_videos`, `media_assets`→`downloaded_videos`, `evidence_items`→`match_signals`.
- `match_scores` + `opportunity_scores` **folded onto `candidate_videos`** (`confidence`/`opportunity` + `*_factors` columns) — one row now tells the whole story; no 3-way join. Trade-off: no score-history/versioning across re-scores (re-scoring overwrites). Re-add versioned score tables if/when that history is needed.
- Deferred (dropped until their phase): `users`, `projects`, `audit_events` (accounts), `leads`, `outreach_drafts` (outreach §13), `audio_fingerprints` + the deep-media columns on the downloaded-videos table (§8 media pipeline).
- **Follow-up: `searches` made per-query, not per-platform.** Originally one row summarized an entire platform's search within a run, throwing away which exact query text was used and how much any single query yielded. `searches` is now one row per individual query (`query`/`query_rank`/`query_source`), and `search_results.canonical_url` is a direct join key into `candidate_videos.video_url` — so "how many videos did this specific search actually lead to" is a plain SQL join, not something reconstructed from logs.

**Enums** (still defined in `app/enums.py`; the deferred ones stay for the API-layer DTOs)
- `job_status`: `queued | running | succeeded | partial | failed | cancelled` (→ `analysis_runs.status`)
- `provider_state`: `pending | running | succeeded | partial | empty | failed | rate_limited | skipped | cancelled` (→ `searches.state`)
- `classification`: `official | possible_official | repost | possible_repost | unrelated | unknown`
- `hydration_source`: `oembed | html_fetch | ytdlp | manual | none`
- Deferred-phase enums (`review_status`, `lead_status`, `media_status`, `draft_tone`, `transcript_source`) remain defined for when their tables return.

---

## 13. Outreach drafts (`drafts/`)

Deterministic Jinja2 templates, selected by `(classification, tone)`. **No LLM.**

**Why templates and not an LLM:** an LLM will happily write "I noticed you reposted my video without credit" for a candidate we classified `possible_repost` at 61% confidence. That's a fabricated accusation sent to a stranger, in the user's name. The template for `possible_repost` says "appears to match" because the template *cannot* say anything else.

The hedge is enforced structurally: templates for `possible_*` classifications only have hedged phrasing available, and a lint step rejects any template variable that would assert something the evidence doesn't support. Drafts are always editable — the user has final say — but the *default* is never an overclaim.

An LLM path remains possible later, behind a strict evidence-pinning validator (every factual sentence must map to a pinned `evidence_ref`) and a cost cap. It is deliberately not in scope.

---

## 14. Configuration

| Variable | Purpose |
|---|---|
| `DATABASE_URL`, `REDIS_URL`, `OBJECT_STORAGE_*` | Infra. |
| `YOUTUBE_API_KEY` | Data API v3. Plain API key — no OAuth needed for public reads. |
| `YOUTUBE_DAILY_UNIT_CAP` | Default `10000`. Counted in Redis — Google won't tell you what's left. Alert at 80%. |
| `SERPER_API_KEY`, `BRAVE_API_KEY`, `SEARXNG_URL` | The search chain. |
| `SERP_BUDGET_PER_JOB` | Default `18` (~6 per platform). |
| `META_APP_ID`, `META_CLIENT_TOKEN` | oEmbed for FB/IG (`{app-id}\|{client-token}`). |
| `ENABLE_YTDLP` | Default **`false`**. |
| `ENABLE_HTML_FETCH` | Default `true` (medium risk — keep it visible and switchable). |
| `ENABLE_INSTAGRAPI` | Hard-wired `false`. Exists so a test can assert it. |
| `SCORE_VERSION` | Pinned weight preset. Bumping it re-computes; it never mutates old rows. |
| `SIGNAL_CACHE_TTL_SECONDS` | Default `86400` (24h). |
| `MEDIA_MAX_UPLOAD_BYTES` | Default 500 MB. |
| `MEDIA_RETENTION_DAYS` | Default `7`. |
| `MEDIA_WORKER_CONCURRENCY` | **`1`.** Raise only on a dedicated node. |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2`. |
| `WHISPER_MODEL`, `WHISPER_COMPUTE_TYPE` | e.g. `large-v3`, `int8`. Falls back to `whisper.cpp` on CPU-only hosts. |

**There are no LLM API keys and no AcoustID key.** Zero paid data or AI APIs is a product constraint, and this service is where it's enforced.

**Secrets:** SOPS (age-encrypted) for the VPS/Compose path.

---

## 15. Scaling

**Start co-located.** One box runs `api`, `worker`, and `media-worker` alongside Postgres, Redis, and MinIO. Deep media analysis is user-triggered and bursty, so the box is idle most of the time — this is fine and it is where we begin.

**Scale in this order:**

1. **`worker` concurrency.** It's I/O-bound, so raising arq's concurrency absorbs a lot of load on one core before anything else is needed.
2. **`api` replicas.** Stateless; add replicas behind Caddy, watch the DB connection pool first.
3. **Split `media-worker` onto its own CPU/RAM-optimized node.** Do this when *any* of these is true:
   - the media queue regularly backs up behind interactive work;
   - FFmpeg/Whisper CPU contention starts degrading normal analysis latency;
   - sustained media CPU utilization exceeds ~60% of the shared box.

   The split is a **deployment change, not a rewrite**: same image, different entrypoint, consuming only the `media` queue. It communicates purely through Redis, Postgres, and MinIO.

**Deployment:** Docker Compose everywhere. Local = the full stack plus SearXNG. Private beta = the same Compose stack on a single **Hetzner or DigitalOcean** VPS with Caddy for automatic TLS. (Hetzner/DO over AWS/GCP deliberately: hyperscaler IP ranges are the ones YouTube blocks hardest for transcript fetching, and there's no credit commitment.) Nightly `pg_dump` to object storage, with a tested restore runbook.

---

## 16. Failure modes

| Failure | What we do |
|---|---|
| YouTube `quotaExceeded` (403) | Job → `partial`; provider run → `rate_limited`. Tell the user it resets tomorrow. |
| Private / deleted video | Typed `404` at submit time, **before** a job is created. |
| All search backends exhausted | Provider run → `rate_limited`, **not** `failed`. The UI says "budget exhausted", not "broken". |
| Transcript IP-blocked from a cloud host | `transcript_source = 'none'`. Carry on. Never a job failure. |
| yt-dlp's TikTok extractor breaks | Expected — it breaks often. Falls through to `thin` hydration; candidate becomes `unknown`. |
| Hydration failed entirely | Classify `unknown`. Correct outcome, not a bug. |
| Caption fully rewritten or translated | Text cosine drops → shingle overlap and the other factors carry it. |
| Generic creator name collides | Handle factor is weighted 0.05 for exactly this reason. |
| `#fyp` / `#viral` inflate hashtag overlap | IDF down-weighting neutralizes ubiquitous tags. |
| Play-button overlay on a thumbnail | Take the minimum Hamming distance across all source resolutions. |
| Repost is mirrored, or rotated >10° | `videohash` fails **by design** → vPDQ and audio fingerprint carry the decision. |
| Reposter replaced or talked over the audio | Fingerprint diverges → visual factors carry it. Never one signal. |
| Music-only video, no speech | Transcript factor is **dropped**, not zeroed (§7.3). |
| pHash false positive on unrelated images | A lone thumbnail match can never exceed `possible_repost`. |
| Corrupt upload | `ffprobe` fails → `media_assets.status = failed`. Temp files still purged. |
| No GPU available | faster-whisper on CPU, or `whisper.cpp`. Slower, not broken. |
| Very long video | Cap keyframe count; sample rather than extract exhaustively. |
| Worker crashes mid-job | arq re-runs it; idempotent upserts prevent duplicate rows. |
| Poison job | Dead-letter after `max_tries`; job → `failed` with a structured error. |
| Provider run stuck in `running` | The reaper transitions it to `failed` after a heartbeat timeout. |

---

## 17. Testing

**The corpus is the real test suite.** `tests/corpus/` holds labeled pairs — known reposts and known non-reposts. Threshold-sweep tests report precision and recall per signal and for the fused score. **Every weight change must be justified against the corpus, not against intuition.** Without it, tuning weights is guessing.

Beyond that:

- **`test_url_parser.py`** — table-driven over ~30 URL shapes (Shorts, live, embed, `youtu.be`, timestamped, playlist-bearing, music.youtube, malformed). Plus a property test: canonicalizing twice gives the same answer.
- **`test_renormalization.py`** — the most important unit test here. A candidate with only text evidence must be scored *fairly on text evidence*, not punished for the media evidence nobody gathered.
- **`test_confidence.py`** — golden-file factor breakdowns; determinism (same evidence in → byte-identical score and factors out).
- **`test_classify.py`** — truth table over all six classifications, explicitly including "a verified aggregator account must not come out as `official`".
- **`test_serp_rotation.py`** — Serper exhausted → Brave; Brave exhausted → SearXNG; everything exhausted → `[]` and `rate_limited`, never a crash.
- **`test_provider_machine.py`** — full transition truth table, plus a reaper test with a simulated stuck run.
- **`test_adapters/`** — contract tests per platform against recorded oEmbed/HTML/SERP payloads. Every adapter returns the same `RawObservation` shape or raises a typed error.
- **`test_audio_index.py`** — duration gate → SimHash prefilter → exact bit-error-rate. Critically: assert the prefilter never discards a true positive.
- **`test_media_pipeline.py`** — a fixture MP4 produces a deterministic videohash within tolerance; a re-encoded copy stays within Hamming ≤2; OCR and transcript golden files.
- **`test_retention.py`** — temp scratch is purged on success **and** on exception; `retain_until` is honored.
- **`test_analyze_url.py`** — integration against a real Redis (testcontainers): enqueue idempotency, retry, dead-letter, and the concurrency of steps 6–8.
- **Compliance test** — asserts `ENABLE_INSTAGRAPI` is `False` and that no session-hijacking library is even importable.

---

## 18. Roadmap

| Milestone | `backend` delivers |
|---|---|
| **1A (done)** | Mock URL flow: FastAPI endpoints returning fixture data through an in-memory daemon-thread runner. |
| **1B (current)** | **arq replaces the daemon thread.** Postgres wired at runtime (Alembic applied). Provider state machine. All three process entrypoints in one image. Providers still stubbed behind the adapter interface. |
| **2** | Server-authoritative URL canonicalization. Real YouTube metadata + thumbnails + quota accounting. Source-signal computation with the 24h Redis cache. **Text and thumbnail comparisons producing real, non-mock confidence scores** — the explainability contract working end to end. |
| **2B** | Transcripts. Handle, hashtag, duration, and temporal comparisons. The full six-way classification. Opportunity scoring. Manual candidate entry. Lead CRUD. |
| **3** | **Search-engine discovery goes live** for FB/IG/TikTok (Serper → Brave → SearXNG). The full hydration ladder. Jinja2 outreach templates. Observability (structlog + OpenTelemetry + Prometheus). |
| **4** | **Media pipeline live:** FFmpeg, keyframe pHash, videohash, the local Chromaprint index, PaddleOCR, faster-whisper. Re-scoring on media completion. |
| **5** | vPDQ + TMK+PDQF integrated. Full-stack fusion. The labeled corpus drives a weight-tuning pass (`SCORE_VERSION` v2.1). Auth staged in (API key → OIDC). |
| **6** | Private-beta deploy (Hetzner/DO + Caddy). Media-node split when load justifies it. Chrome-extension endpoints. |
