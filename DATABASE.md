# Database — schema, fields, and data flow

Seven tables in Postgres, plus the actual video files in MinIO (an
S3-compatible object store). This doc explains what each table is for, what
every field means, and the order data flows through them on a real run. See
[Docs/Context/02-backend.md §12](Docs/Context/02-backend.md) for the formal
DDL and [Docs/Plans/07](Docs/Plans/07-db-persistence-and-scoring.md) for why
the schema looks like this (it replaced a fifteen-table design that was hard
to read — see that plan's "Completion notes" for the before/after).

For connection settings and day-to-day Docker commands, see the
[README's "Docker basics" section](README.md#docker-basics--day-to-day-commands).

## Where the data physically lives

Two separate local Docker containers, both bind-mounted to `./data/` on the host
(`./data/postgres`, `./data/minio` — Docs/Plans/09). Being a bind mount rather
than a named volume is deliberate: this data survives **even**
`docker compose down -v`. Back up by copying `./data`.

| What | Where | How to browse it |
|---|---|---|
| Every table below (structured data) | Postgres, container `cdf-backend-postgres-1`, port **5433** | pgAdmin at **http://localhost:5050** (pre-wired to this Postgres, `docker compose up -d pgadmin`), or `docker exec -it cdf-backend-postgres-1 psql -U cdf -d cdf` |
| The actual `.mp4` files | MinIO, container `cdf-backend-minio-1`, bucket `cdf-media` | Browser → **http://localhost:9001** (login `minioadmin`/`minioadmin`) |

The database never stores video bytes — a row in `downloaded_videos` stores
a `storage_key` (a path string), and that path is where the real file sits
inside the MinIO `cdf-media` bucket. Database and file store are linked by that
path, nothing more.

## The pipeline, table by table, in the order they fill

Running `uv run python scripts/analyze_and_store.py "<youtube-url>"` writes
rows in exactly this order. This is the order to check them in when
verifying a run:

```
youtube_videos                     (1)  the source video
      │
      ▼
analysis_runs                      (2)  one row = one run; every table below links back to this id
      │
      ▼
searches                           (3)  one row per INDIVIDUAL query executed (a run does ~5)
      │
      ▼
search_results                     (4)  every raw hit each query returned, verbatim
      │
      ▼  (filtered + deduped down to real TikTok video URLs)
candidate_videos                   (5)  one row per candidate — URL, handle, verdict, BOTH scores
      │
      ├──▼ downloaded_videos       (6)  the video file actually pulled for this candidate
      │
      └──▼ match_signals           (7)  every individual comparison behind this candidate's confidence
```

`downloaded_videos` and `match_signals` both branch off `candidate_videos` —
for one candidate there's one scoring row (folded onto `candidate_videos`
itself), one downloaded file, and several (typically 5–7) `match_signals`
rows.

---

## How every table connects — the ID map

This is the piece that ties the whole document together: **every table
links to another by storing that other table's `id` in a column named
`..._id`.** Once you know which column points where, you can start at any
one row, anywhere, and walk the entire chain — backward to find where it
came from, or forward to find what it led to. There is exactly **one
exception**, called out below, that links by matching a URL value instead of
an id.

| This column… | …lives in table… | …points to… | …which tells you |
|---|---|---|---|
| `analysis_runs.youtube_video_id` | `analysis_runs` | `youtube_videos.id` | which source video this run analyzed |
| `searches.analysis_run_id` | `searches` | `analysis_runs.id` | which run this one query belongs to |
| `search_results.search_id` | `search_results` | `searches.id` | which query produced this raw hit |
| `search_results.canonical_url` ⚠️ | `search_results` | `candidate_videos.video_url` | which candidate this hit became, if any — **matched by normalized URL text, not a numeric id** (see below) |
| `candidate_videos.analysis_run_id` | `candidate_videos` | `analysis_runs.id` | which run found this candidate |
| `candidate_videos.youtube_video_id` | `candidate_videos` | `youtube_videos.id` | which source video this candidate is being compared against |
| `downloaded_videos.candidate_video_id` | `downloaded_videos` | `candidate_videos.id` | which candidate this downloaded file belongs to (NULL if it's a source-video download instead) |
| `downloaded_videos.youtube_video_id` | `downloaded_videos` | `youtube_videos.id` | set instead of the row above, when the download IS the source video, not a candidate |
| `match_signals.candidate_video_id` | `match_signals` | `candidate_videos.id` | which candidate this one comparison was computed for |

**⚠️ The one exception:** every other link is a real foreign key — an id
copied verbatim from one table into another. `search_results` →
`candidate_videos` is different: it's matched by **comparing normalized URL
text** (`search_results.canonical_url = candidate_videos.video_url`),
because a search result exists *before* we know whether it'll become a
candidate, and the same video can be found by more than one query. There's
no ambiguity in practice — `canonical_url` is built by the exact same
normalization function (`discovery/dedupe.py::canonicalize_url`) that
produces `candidate_videos.video_url`, so the strings always match exactly
when a real link exists.

### Walking the chain — one candidate, start to finish

Say you're looking at one row in `candidate_videos` and want its whole
story: where it came from, what search found it, and what it led to. Every
step is just "take this column's value, look it up as the `id` in another
table." (IDs below are short placeholders standing in for real UUIDs, to
keep the walk-through readable.)

```
START — one row in candidate_videos:
    id                = cand-999
    analysis_run_id   = run-123        ─┐  which run found this
    youtube_video_id  = yt-abc         ─┼─ which source video it's compared against
    video_url         = "https://tiktok.com/@x/video/1"

◄── STEP BACK to the run:  analysis_runs  where id = run-123
        youtube_video_id = yt-abc                (confirms same source video)

◄── STEP BACK further to the source video:  youtube_videos  where id = yt-abc
        title = "..."   channel_title = "..."     (what we were searching for)

◄── STEP SIDEWAYS to the search that found it:
        search_results  where canonical_url = "https://tiktok.com/@x/video/1"
            → search_id = search-77
        searches  where id = search-77
            → query = '(site:tiktok.com) "..." ...'   query_rank = 1

──► STEP FORWARD to what this candidate led to:
        downloaded_videos  where candidate_video_id = cand-999
            → storage_key = "candidates/run-123/....mp4"   (the real file in MinIO)
        match_signals  where candidate_video_id = cand-999
            → up to 7 rows: title_cos, handle_jw, thumb_phash, ...
              (why it scored what candidate_videos.confidence says it scored)
```

That's the complete chain — source video → run → search query → candidate →
downloaded file + score breakdown — reached using nothing but four id
look-ups (and the one URL match). The "Trace one run from start to finish"
queries further down do this same walk in real SQL, one step at a time.

### The same walk, with real data from an actual run

Everything below is genuine output from one real run of this pipeline (the
Rick Astley test video) — not invented. Follow the **bold IDs** as they get
picked up and reused at each step; that's the entire mechanism.

**Step 0 — pick a `candidate_videos` row to start from:**
```
id                = e9bc143a-ce2f-4419-931a-999e228a8a88
analysis_run_id   = 0da4a051-cf4b-4bcf-b6fa-efdbafdc9353
youtube_video_id  = 1ce0ab1d-6e92-48a6-b18d-ba5fc3185c44
video_url         = https://www.tiktok.com/@rickastleyofficial/video/7593022588272561430
handle            = rickastleyofficial
classification    = possible_official
confidence        = 25          opportunity = 50
```

**Step 1 — take `analysis_run_id` (`0da4a051-...`), look it up in `analysis_runs`:**
```sql
select id, youtube_video_id, status from analysis_runs
where id = '0da4a051-cf4b-4bcf-b6fa-efdbafdc9353';
```
```
id                = 0da4a051-cf4b-4bcf-b6fa-efdbafdc9353
youtube_video_id  = 1ce0ab1d-6e92-48a6-b18d-ba5fc3185c44   ← matches Step 0, confirms same run
status            = succeeded
```

**Step 2 — take `youtube_video_id` (`1ce0ab1d-...`), look it up in `youtube_videos`:**
```sql
select id, platform_video_id, title, channel_title from youtube_videos
where id = '1ce0ab1d-6e92-48a6-b18d-ba5fc3185c44';
```
```
id                 = 1ce0ab1d-6e92-48a6-b18d-ba5fc3185c44
platform_video_id  = dQw4w9WgXcQ
title              = Rick Astley - Never Gonna Give You Up (Official Video) (4K Remaster)
channel_title      = Rick Astley
```
Now you know exactly what this candidate is being checked against.

**Step 3 — go sideways: take the candidate's `video_url` and find it in `search_results.canonical_url`, then follow to `searches`:**
```sql
select s.id as search_id, s.query, s.query_rank, s.query_source
from search_results sr join searches s on s.id = sr.search_id
where s.analysis_run_id = '0da4a051-cf4b-4bcf-b6fa-efdbafdc9353'
  and sr.canonical_url = 'https://www.tiktok.com/@rickastleyofficial/video/7593022588272561430';
```
```
search_id     = 070b2776-700c-4138-844d-04e134fbfe4c
query         = (site:tiktok.com) rickastley
query_rank    = 3
query_source  = handle_guess
```
So this exact candidate was found by the **3rd** query tried — a plain handle
guess, not the more precise title search. That's real, useful information
you'd never get from the final confidence number alone.

**Step 4 — go forward: take `candidate_videos.id` (`e9bc143a-...`), find the downloaded file:**
```sql
select storage_key, content_sha256, size_bytes from downloaded_videos
where candidate_video_id = 'e9bc143a-ce2f-4419-931a-999e228a8a88';
```
```
storage_key     = candidates/0da4a051cf4b4bcfb6faefdbafdc9353/7593022588272561430-2d9c8863.mp4
content_sha256  = 2d9c88639436d97c972f5ee3aa69fba1a471b0f5cf2088c60ab36f2664f33638
size_bytes      = 1906486
```
That `storage_key` is the exact path open in the MinIO console (bucket `cdf-media`)
to play the actual downloaded video.

**Step 5 — same `candidate_videos.id`, find why it scored `confidence = 25`:**
```sql
select signal, value, strength from match_signals
where candidate_video_id = 'e9bc143a-ce2f-4419-931a-999e228a8a88'
order by strength desc nulls last;
```
```
signal            value                        strength
────────────────  ───────────────────────────  ────────
handle_jw         {"raw": 1.0}                 1.0        ← perfect handle match
thumb_phash       {"raw_hamming": 26}           0.1875     ← thumbnails don't look alike
description_cos   {"raw": 0.144}                0.144      ← weak text overlap
title_cos         {"raw": 0.085}                0.085      ← weak text overlap
duration          {"raw_delta_seconds": -197}   0.0        ← very different length
recency           {"raw_delta_days": 5919}      0.0        ← posted ~16 years apart
```
Reading this: the handle is a perfect match (this really is Rick Astley's
real account), but the specific video content, length, and post date don't
line up with the source — which is exactly why the verdict landed on
`possible_official` (real account, not a content match) instead of a
straight `repost`.

**The whole chain, id by id:**
```
1ce0ab1d (youtube_videos)
   ▲ youtube_video_id
0da4a051 (analysis_runs)
   ▲ analysis_run_id
e9bc143a (candidate_videos) ──── video_url ────► canonical_url on a search_results row
   │ candidate_video_id                                │ search_id
   ├──────────────► 129928c1 (downloaded_videos)        ▼
   └──────────────► 6 rows in match_signals         070b2776 (searches, query_rank=3)
```

---

## 1. `youtube_videos` — the source video

The YouTube video you gave the pipeline — the one you're checking for
reposts of. One row per **unique** video; analyzing the same video twice
reuses this row (keyed on `platform_video_id`) instead of duplicating it.

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | Primary key — every other table's `youtube_video_id` points here. |
| `platform_video_id` | text | YouTube's own video ID, e.g. `dQw4w9WgXcQ`. **Unique** — this is what makes re-analysis reuse the row. |
| `canonical_url` | text | The clean, full YouTube URL. |
| `title` | text | Video title. |
| `description` | text | Video description. |
| `channel_id` | text | YouTube's internal channel ID. |
| `channel_title` | text | The channel's display name, e.g. "Rick Astley". |
| `channel_handle` | text | The channel's `@handle`, e.g. `@RickAstleyYT`. |
| `duration_seconds` | int | Video length. |
| `published_at` | timestamp | When it was uploaded. |
| `tags` | jsonb | The video's tags, as `{"tags": [...]}`. |
| `stats` | jsonb | `{"view_count", "like_count", "comment_count"}`. |
| `thumbnails` | jsonb | Thumbnail URL(s), as `{"thumbnail": "..."}`. |
| `created_at` | timestamp | When this row was first written. |

## 2. `analysis_runs` — one row per run (the tracking ID)

Every time you run the pipeline, exactly one row is created here. Its `id`
is the thread that ties every other row from that run together — it's also
what appears in the terminal logs as `run_id=run:<hex12>`.

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | The run's tracking ID. |
| `youtube_video_id` | uuid | Which source video this run analyzed → `youtube_videos.id`. |
| `status` | text | `running` → `succeeded` / `partial` (some candidates failed, run still finished) / `failed` (couldn't even start, e.g. bad YouTube URL). |
| `attempt` | int | Retry counter — `0` for a first try. |
| `error` | jsonb | Populated only if `status = failed`. |
| `started_at` / `finished_at` | timestamp | When the run began/ended. |
| `created_at` | timestamp | |

## 3. `searches` — one row per INDIVIDUAL query actually executed

A run doesn't do just one search per platform — `discovery/query_builder.py`
builds a small battery of ranked queries per platform (e.g. "exact title +
channel name", then "handle guess", then "title only"), most-precise-first.
**Every one of those queries gets its own row here** — not just a count, the
*exact query text* that was sent, so you can see precisely what was searched
for and how well each specific query performed.

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | |
| `analysis_run_id` | uuid | Which run this query belongs to → `analysis_runs.id`. |
| `platform` | text | `tiktok` (currently the only one wired up). |
| `provider` | text | Which search backend did the work, e.g. `searxng`. |
| `query` | text | **The exact text sent to the search engine**, e.g. `(site:tiktok.com) "Rick Astley - Never Gonna Give You Up" Rick Astley`. |
| `query_rank` | int | Its position in the most-precise-first battery (`1` = tried first). |
| `query_source` | text | Which source signal produced it: `title+channel`, `handle_guess`, `title_only`, `distinctive_phrase`, `noun_chunk`, `rare_hashtag`, or `llm` (Gemini-generated — see [Docs/Plans/08](Docs/Plans/08-gemini-queries-and-matching.md); falls back to the rule-based sources above on any Gemini failure, so `llm` rows only ever appear when it actually worked). |
| `state` | text | `running` → `succeeded` / `empty` (this query worked, found nothing — a real, valid answer) / `failed` (this specific query broke). |
| `result_count` | int | How many raw hits **this one query** returned. |
| `error` | jsonb | Populated only on `failed`. |
| `started_at` / `finished_at` | timestamp | |

A run with 5 queries against TikTok produces 5 rows here, each independently
scored on how well it did — so "which search phrasing actually works" is a
question you can answer by looking at the data, not by guessing.

## 4. `search_results` — every raw hit, verbatim

The full paper trail: every single URL a search returned, before any
filtering. Includes results that later got thrown out (wrong platform,
duplicates). This is what lets you answer "did the search even see this
video, and did we discard it or never find it at all?" — and, joined against
`candidate_videos`, exactly **how many real videos each search led to**.

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | |
| `search_id` | uuid | Which individual query produced this hit → `searches.id`. |
| `platform` | text | |
| `result_url` | text | The URL exactly as the search engine returned it. |
| `canonical_url` | text | The same URL normalized the same way `discovery/dedupe.py` normalizes candidate URLs — this is what makes it a **direct, exact join key** against `candidate_videos.video_url` (no fuzzy string matching needed to answer "did this hit become a real candidate?"). |
| `payload` | jsonb | The raw result data as received (title, snippet, etc.). |
| `created_at` | timestamp | |

**Counting how much a search actually led to** — this is the query that
answers the "how many videos did each search scrape" question directly:
```sql
select s.query, s.query_source, count(sr.id) as raw_hits,
       count(cv.id) as became_candidates
from searches s
left join search_results sr on sr.search_id = s.id
left join candidate_videos cv
  on cv.video_url = sr.canonical_url and cv.analysis_run_id = s.analysis_run_id
where s.analysis_run_id = '<run-id>'
group by s.id, s.query, s.query_source
order by s.query_rank;
```

## 5. `candidate_videos` — the main table: each possible repost + its verdict AND scores

**This is the one to open first when checking a run's results.** One row per
TikTok video that made it past filtering/deduping — with everything about
it, including both scores, folded onto this single row (no joins needed).

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | Primary key — `downloaded_videos.candidate_video_id` and `match_signals.candidate_video_id` point here. |
| `analysis_run_id` | uuid | Which run found this candidate. |
| `youtube_video_id` | uuid | Which source video it's being compared against. |
| `platform` | text | `tiktok`. |
| `video_url` | text | The candidate's TikTok URL. **Unique per `(analysis_run_id, video_url)`** — reprocessing the same URL in the same run updates this row instead of duplicating it. |
| `handle` | text | The TikTok creator's `@handle`. |
| `hydration_source` | text | Which tool actually got this candidate's details: `ytdlp` (best/primary), `oembed` (fallback), `html_fetch` (scraper fallback), or `none`. |
| `hydration_thin` | bool | `true` if we got almost nothing usable for this candidate — an honest "we don't know" signal, not a silent failure. |
| `hydrated_metadata` | jsonb | The full raw details pulled for this candidate (title, caption, stats, thumbnail URL, etc.) — everything the hydration step produced. |
| `title`, `caption`, `author_name`, `sound_name` | text | The same fields promoted out of `hydrated_metadata` into real columns (Docs/Plans/09) — so they're directly sortable/filterable in pgAdmin without digging into JSON. `author_name` is the display name, not the `@handle`; `sound_name` is the TikTok track/sound. |
| `duration_seconds`, `published_at`, `thumbnail_url` | int / timestamp / text | Same idea — promoted for direct querying. |
| `view_count`, `like_count`, `comment_count`, `share_count` | bigint | Engagement counts (Docs/Plans/09) — feed directly into `opportunity`. Comment/share counts are now reliably populated (previously only present when the HTML scraper, not yt-dlp, hydrated the candidate). |
| `pipeline_state` | text | Which stage this candidate has reached: `discovered` → `hydrated` → `downloaded` → `scored`, or one of the `*_failed` terminals (Docs/Plans/09). This is what makes `--resume` work — a resumed run re-queries this column for "what's left to do" instead of tracking progress anywhere else. |
| `error` | jsonb | Set when `pipeline_state` is a `*_failed` value — `{"stage": ..., "message": ...}`. |
| `discovered_rank` | int | This candidate's position in the run's overall discovery order (ordered by which query found it and its rank within that query's search results) — mostly useful for debugging/audit, not load-bearing for scoring. |
| `search_id` | uuid | Which `searches` row found this candidate first. |
| `classification` | text | The final verdict: `official` / `possible_official` / `repost` / `possible_repost` / `unrelated` / `unknown`. |
| `classification_reason` | jsonb | Why — which signals were available and whether the handle looked official. |
| `confidence` | int (0–100) | **"Is this the same video?"** The weighted score. `NULL` if scoring never ran. |
| `confidence_factors` | jsonb | The per-signal weighted breakdown that produced `confidence` — see `match_signals` for the human-readable version of the same thing. |
| `opportunity` | int (0–100) | **A completely different question: "is this worth acting on?"** Deliberately never blended with `confidence` — a certain-but-worthless finding (e.g. a dead, unreachable account) shouldn't get inflated by a high confidence number. |
| `opportunity_factors` | jsonb | Breakdown: distribution gap, view/like counts, contactability, recency. |
| `score_version` | text | Which version of the **confidence** formula produced this row's numbers — `v2.0` (frozen) or `v3.0` (current, [Docs/Plans/08](Docs/Plans/08-gemini-queries-and-matching.md)) — so if the formula changes later, old scores stay explainable instead of silently meaning something different. `v2.0` rows are never rewritten; a re-tune always ships as a new version number. Note: it tracks `confidence` specifically; `opportunity` doesn't have its own separate version tracked in this column. |
| `created_at` | timestamp | |

## 6. `downloaded_videos` — the actual video file we pulled

One row per video file downloaded to MinIO — for a candidate, or (separately)
for the source YouTube video itself if that was downloaded too.

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | |
| `candidate_video_id` | uuid | Set when this file is a candidate's video. |
| `youtube_video_id` | uuid | Set instead when this file is the *source* YouTube video (one or the other, not both). |
| `storage_key` | text | **The path to the actual file inside the MinIO `cdf-media` bucket.** This is the link between the database and the real video bytes. |
| `content_sha256` | text | A fingerprint of the file's actual contents — two different URLs that happen to be the same underlying video will share this hash. |
| `source_url` | text | The URL it was downloaded from. |
| `size_bytes` | bigint | File size. |
| `status` | text | `succeeded` (currently the only path that reaches this table — failed downloads aren't persisted). |
| `retain_until` | timestamp | When this file becomes eligible for cleanup. |
| `created_at` | timestamp | |

## 7. `match_signals` — the "show your work" table

Every *individual* comparison that went into a candidate's `confidence`
score — one row per signal. This is what lets you see exactly *why* a
candidate scored what it scored, not just the final number.

| Field | Type | Meaning |
|---|---|---|
| `id` | uuid | |
| `candidate_video_id` | uuid | Which candidate this comparison belongs to. |
| `signal` | text | Which comparison — see the table below. |
| `value` | jsonb | The raw, un-normalized result, e.g. `{"raw": 0.62}` or `{"raw_hamming": 6}` — the number a human would actually want to see ("Hamming distance 6" means something; a normalized 0.81 alone doesn't). |
| `strength` | numeric (0–1) | The normalized version of `value`, on the same 0–1 scale for every signal type, and the exact number that fed into `candidate_videos.confidence`. |
| `created_at` | timestamp | |

**The `signal` values that exist today** (computed without deep media analysis):

| `signal` | What it compares | Counts toward `confidence`? |
|---|---|---|
| `title_cos` | Source title vs. candidate caption (semantic similarity, text normalized first — emoji/hashtags/"(Official Video)"-style boilerplate stripped) | Yes |
| `handle_jw` | Candidate's handle vs. the source channel's cross-platform handle guesses | Yes |
| `thumb_phash` | Thumbnail visual similarity (perceptual hash distance) | Yes |
| `duration` | How close the candidate's length is to the source's | Yes |
| `recency` | How close the candidate's post date is to the source's | Yes |
| `description_cos` | Source description vs. candidate caption | Yes (as of `v3.0`; recorded-only under `v2.0`) |
| `hashtag_jaccard` | Hashtag overlap | Yes (as of `v3.0`; recorded-only under `v2.0`) |
| `sound_match` | The TikTok clip's `♬` sound/music name vs. the source title/channel — catches reposts where the caption was rewritten but the original audio was kept | Yes, `v3.0` only |
| `entity_overlap` | Proper nouns / numbers / scorelines (e.g. "Ronaldo", "Portugal", "2-1") shared between source and candidate text — damped so a single coincidental match can't look like strong evidence | Yes, `v3.0` only |

`sound_match` and `entity_overlap` are new in `v3.0` — they don't exist on
`v2.0`-scored rows.

**Signals that don't exist yet** (need deep video/audio analysis — a future
build, not wired in): `videohash`, `vpdq`, `tmk_pdqf`, `audio_fp`, `ocr_text`,
`transcript`. You won't see these in `match_signals` today — when a signal
can't be computed, it's simply absent, never a fake zero.

---

## Practical queries

**"Did the last run work, and what did it find?"**
```sql
select video_url, classification, confidence, opportunity
from candidate_videos
order by confidence desc nulls last;
```

**Trace one run from start to finish:**
```sql
-- 1. find the run
select id, status, created_at from analysis_runs order by created_at desc limit 1;

-- 2. every query it ran, and how many raw hits each one got (paste the run id)
select query_rank, query_source, query, state, result_count
from searches where analysis_run_id = '<run-id>' order by query_rank;

-- 3. how many of those hits actually became real candidates, per query
select s.query_rank, s.query_source, count(sr.id) as raw_hits,
       count(cv.id) as became_candidates
from searches s
left join search_results sr on sr.search_id = s.id
left join candidate_videos cv
  on cv.video_url = sr.canonical_url and cv.analysis_run_id = s.analysis_run_id
where s.analysis_run_id = '<run-id>'
group by s.id, s.query_rank, s.query_source order by s.query_rank;

-- 4. its candidates
select video_url, classification, confidence
from candidate_videos where analysis_run_id = '<run-id>'
order by confidence desc nulls last;

-- 5. the score breakdown for one candidate (paste the candidate id)
select signal, value, strength from match_signals
where candidate_video_id = '<candidate-id>'
order by strength desc nulls last;

-- 6. the downloaded file for that candidate
select storage_key, content_sha256, size_bytes
from downloaded_videos where candidate_video_id = '<candidate-id>';
```

**Sanity counts** (a zero somewhere tells you where a run stopped early):
```sql
select
  (select count(*) from analysis_runs)     as runs,
  (select count(*) from searches)          as queries_run,
  (select count(*) from candidate_videos)  as candidates,
  (select count(*) from downloaded_videos) as downloads,
  (select count(*) from match_signals)     as signals;
```

## What's deliberately not in this database (yet)

These were part of the original design but are dropped until the phase that
needs them actually gets built — no empty tables cluttering pgAdmin in the
meantime:

- **Accounts/campaigns** (`users`, `projects`, `audit_events`) — no
  multi-user support yet.
- **Outreach** (`leads`, `outreach_drafts`) — nothing acts on a finding yet.
- **Deep media fingerprints** (`audio_fingerprints`, and the `ffprobe` /
  `videohash` / `vpdq` / `tmk` / `ocr_spans` / `transcript` columns) — these
  need `ffmpeg`/`fpcalc` installed and a separate media-analysis pipeline
  that isn't built yet (see `app/media/` — all stubs today).
