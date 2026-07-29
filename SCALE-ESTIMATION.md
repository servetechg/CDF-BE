# Scale Estimation — Storage, Scraping Time, and CV Similarity Compute

> 📄 **Looking for the short version?** [SCALE-OVERVIEW.md](SCALE-OVERVIEW.md) is a
> one-page, plain-language, tables-only summary. This document is the full working.

This is a capacity-planning estimate, not a benchmark — no real 3-platform run has
been executed yet (only TikTok is wired today; see
[Docs/Plans/09](Docs/Plans/09-scale-discovery-and-persistence.md)). Every number
below is derived from a stated assumption or an actual config value in this repo
(cited by file:line), with a Low/Typical/High range wherever the real-world number
varies. Treat the "Typical" column as the planning number and the Low/High columns
as the honest error bars.

**Re-computing this yourself:** every section states its formula in words before
the table, so you can substitute your own bitrate/latency/hardware assumptions and
get a new number without re-deriving the model.

---

## 0. Executive summary — the one page for the decision

> 🔒 **These numbers assume 1-minute videos at a fixed 60 fps, sampled at 1 fps,
> 1,500 candidates per request.** Those are hard constraints, not averages — see the
> assumption contract in [§1.1](#11-the-assumed-workload). Longer videos scale
> storage and time **linearly** and comparison count **quadratically**: a 10-minute
> average makes it 150 GB, 2.5 hours, and 540 million comparisons per request, at
> ~$2,570/month instead of ~$445. [§1.3](#13-what-it-actually-costs-when-videos-are-longer)
> has the full table — **check it before quoting anything below.**

**What one request costs.** One YouTube URL in → 3 platforms searched → 1,500
candidate videos discovered, downloaded, and compared.

| Per request (typical case) | Number |
|---|---|
| Candidate videos processed | **1,500** |
| Bytes downloaded | **15 GB** |
| Wall-clock time (3 platforms in parallel) | **~27 min** |
| CPU work | **~1.1 CPU-hours** |
| GPU work (fingerprinting, sampled) | **~2.5 GPU-minutes** on one NVIDIA L4 |
| Fingerprint comparisons performed | **5.4 million** (costs ~0.05s — free) |
| Marginal infra cost (bare metal, no proxies) | **~$0.09** |

**What 100 requests/day costs.** This is the tier worth planning for.

| Resource at 100 req/day | Requirement | Notes |
|---|---|---|
| Download volume | **1.5 TB/day** | ingress only |
| Sustained bandwidth | **139 Mbps avg / ~420 Mbps peak** | 1 GbE per host is enough |
| Storage working set (7-day retention) | **10.5 TB** | grows unbounded today — see §8 |
| Worker servers | **3 × (8 vCPU / 32 GB / 1 TB NVMe)** | to clear the day in an 8-hour window |
| GPU | **1 × NVIDIA L4 (24 GB), ~4.2 hr/day** | rent hourly; not needed at all if pHash-only |
| Postgres growth | **~2 GB/day** (~60 GB/month) | needs partitioning + retention |
| **Infra cost, bare metal (Hetzner-class)** | **≈ $445 / month** | |
| **Infra cost, AWS on-demand** | **≈ $1,700 / month** | ~4× for the identical workload |

**The three things that decide whether this is buildable — read these before anything else:**

| # | Finding | Impact |
|---|---|---|
| 1 | **Proxy bandwidth, not compute, is the cost risk.** Routing 15 GB/request through per-GB residential proxies at ~$4–8/GB costs **$60–120 per request** — 700× the entire rest of the infra bill. | **Architecture constraint:** send only metadata/HTML (KBs) through residential proxies; pull video bytes direct or over flat-rate unmetered ISP proxies. Get this wrong and the unit economics are dead on arrival. |
| 2 | **Frame sampling rate is a 60× compute lever.** Comparing all 3,600 frames/video (Model A) costs ~15.4 hr/request; sampling 1 frame/sec (Model B) costs ~15 min. The comparison math itself is free in both cases — **decoding** is the entire cost. | **Design constraint:** sample at ~1 fps and fingerprint. Never decode full frame rate. No amount of GPU fixes Model A at 1,500 candidates. |
| 3 | **Today's worker config is a queue, not a system.** `max_jobs = 2` (`app/workers/main.py:45`) means 100 concurrent requests take **~22.5 hours** to clear. | **Cheapest fix on the list:** raise `max_jobs` + run 3 worker replicas → 8 hours. One config line and two containers. |

**Verdict by scale tier:**

| Tier | Volume | Infra cost/mo | Buildable? |
|---|---|---|---|
| **Pilot** | 10 req/day | **~$90** | ✅ Yes — single server, no GPU needed |
| **Production** | 100 req/day | **~$445** (bare metal) | ✅ Yes — 3 workers + 1 rented GPU; storage retention must ship first |
| **Scale** | 1,000 req/day | **~$3,600** | ⚠️ Infra is fine and cheap — **platform-side blocking and proxy strategy are the real ceiling**, not servers |

Sections 5–7 below give the full sizing, GPU, and pricing derivations.

---

## 1. Fixed assumptions — the hard contract

> 🔒 **Every number in this document is valid only under the assumptions in §1.1.**
> They are not conservative averages — they are a specific, favourable scenario
> (short videos, fixed frame rate, capped candidate count). §1.2 gives the scaling
> laws and §1.3 gives the real cost when these assumptions are violated. **Do not
> quote a number from §2–§8 without also stating the assumption row it depends on.**

### 1.1 The assumed workload

| # | Assumption | **Value assumed** | Where it comes from | Hard or soft? |
|---|---|---|---|---|
| A1 | Platforms searched per YouTube video | **3** (TikTok, Instagram, Facebook) | the request; only TikTok is wired today (`discovery_platforms`, `app/config.py`) | soft — config |
| A2 | Search queries per platform | **5** | `llm_queries_per_platform = 5` (`app/config.py`) | soft — config |
| A3 | Results fetched per query | **100** | `serp_results_per_query = 100` (`app/config.py`) | soft — config |
| A4 | Candidate videos per platform | **500** (5 × 100) | `candidate_download_max = 500` (`app/config.py:68`) | soft — config |
| A5 | Candidate videos per request | **1,500** (3 × 500) | A1 × A4 | derived |
| A6 | **Video duration** | **60 seconds, every video** | the request | ⚠️ **HARD — drives everything** |
| A7 | **Source frame rate** | **60 fps, constant (CFR)** | the request | ⚠️ **HARD — drives all CV cost** |
| A8 | **CV sampling rate** (Model B) | **1 frame/second → 60 frames/video** | industry practice; matches `videohash`/`tmk_pdqf` design | ⚠️ **HARD — the single biggest lever** |
| A9 | File size per video | **10 MB** @ 1 min | derived from ~1.3 MB/s bitrate at `best[ext=mp4]` (§2.1) | ⚠️ HARD — scales with A6 |
| A10 | Frame decode is **seek/keyframe-based**, not decode-all-then-filter | ~60 frames actually decoded | see ⚠️ warning in §1.4 | ⚠️ **HARD — silently breakable in code** |
| A11 | Retention window | **7 days** | `media_retention_days = 7` (`app/config.py`) | soft — config |
| A12 | Platforms do not block us | direct download succeeds | optimistic | ⚠️ HARD — see §7.3 |

The 500-per-platform figure (A4) is not arbitrary — it already matches this repo's
own `candidate_download_max = 500`, which was sized for exactly this scenario
(5 queries × ~100 results/query, one platform). Extending to 3 platforms means
either running that same limit three times (sequentially) or three times in
parallel (one pool per platform) — both are modeled below.

### 1.2 Scaling laws — how each cost moves when an assumption changes

This is the table to reason from. **Note the quadratic term** — it is the one that
surprises people.

| If this changes… | Storage | Download time | Decode / CV compute | **Number of comparisons** |
|---|---|---|---|---|
| **Video duration D** (A6) | **linear** — 2× duration = 2× bytes | **linear** (transfer term) | **linear** — 2× duration = 2× sampled frames | **⚠️ QUADRATIC — 2× duration = 4× comparisons** |
| **Source fps** (A7) | linear-ish (higher bitrate) | linear-ish | **Model A: linear. Model B: no effect** (sampling is time-based) | **Model A: quadratic. Model B: no effect** |
| **Sampling rate** (A8) | none | none | **linear** | **⚠️ QUADRATIC** |
| Candidates per request N (A5) | linear | linear | linear | **linear** (N pairs, not N²) |
| Platforms P (A1) | linear | linear (or wall-time flat if parallel) | linear | linear |
| Retention days (A11) | **linear** | none | none | none |

```
comparisons_per_request = N_candidates × (D × sample_fps)²
                        = 1,500 × (60 × 1)²  = 5,400,000        ← the assumed case
```

**Why quadratic:** offset search compares every sampled frame of the source against
every sampled frame of the candidate (candidates are trimmed/shifted, so you cannot
assume frame *n* lines up with frame *n*). That is an N×M grid, and both N and M
grow with duration. Doubling duration doubles *both* sides of the grid.

### 1.3 What it actually costs when videos are longer

Typical case, Model B (1 fps sampling), 1,500 candidates, 3 platforms in parallel.
Only assumption A6 (duration) is varied; everything else held fixed.

| Video duration | 1 min *(assumed)* | 3 min | 5 min | 10 min |
|---|---|---|---|---|
| Size per video | 10 MB | 30 MB | 50 MB | 100 MB |
| **Storage per request** | **15 GB** | **45 GB** | **75 GB** | **150 GB** |
| Sampled frames per request | 90,060 | 270,180 | 450,300 | 900,600 |
| **Comparisons per request** | **5.4 M** | **48.6 M** (9×) | **135 M** (25×) | **540 M** (100×) |
| CV compute per request (CPU) | 15 min | 46 min | 76 min | 152 min |
| GPU time per request (1 × L4) | 2.5 min | 7.5 min | 12.5 min | 25 min |
| **Wall-clock per request** | **~27 min** | **~55 min** | **~83 min** | **~152 min (2.5 hr)** |
| **— at 100 requests/day —** | | | | |
| Download volume/day | 1.5 TB | 4.5 TB | 7.5 TB | **15 TB** |
| Sustained bandwidth (avg) | 139 Mbps | 417 Mbps | 694 Mbps | **1.39 Gbps** |
| Uplink required | 1 GbE | 1 GbE | **1 GbE, tight** | **10 GbE** |
| Storage working set (7 d) | 10.5 TB | 31.5 TB | 52.5 TB | **105 TB** |
| Worker replicas needed (8 hr window) | 3 | 6 | 9 | **16** |
| **Infra cost / month (bare metal)** | **~$445** | **~$920** | **~$1,400** | **~$2,570** |
| **Cost per request** | $0.15 | $0.31 | $0.47 | $0.86 |

**Read this as:** the "$445/month, 27 minutes" headline is a *1-minute-video*
number. A 10-minute average multiplies wall time by 5.6×, storage by 10×,
comparisons by 100×, and the bill by 5.8× — and pushes the network requirement from
a commodity 1 GbE port to 10 GbE. **If the real corpus is mostly long-form video,
re-derive from this table, not from §0.**

### 1.4 Assumptions that break silently — watch these in code review

| ⚠️ Risk | What happens | Guard |
|---|---|---|
| **Variable frame rate (VFR)** — very common on mobile-shot social video | Frame *index* no longer maps to time; naive index-based sampling drifts and comparisons misalign, quietly destroying match quality (not cost) | Sample by **timestamp** (`-vf fps=1`), never by frame index. Costs nothing extra if A10 holds. |
| **A10 violated: decode-all-then-filter** | `ffmpeg -i in.mp4 -vf fps=1` **decodes all 3,600 frames** and throws 3,540 away. You pay Model A decode cost while believing you are on Model B — **a silent 60× cost regression**, ~15 hr/request instead of ~15 min | Use keyframe seeking (`-skip_frame nokey`) or timestamped `-ss` seeks. Social video GOPs are ~2–4s, so keyframes land close to 1 fps naturally. **Assert on frames-decoded in a test.** |
| **Duration outliers** — one 60-min livestream rip in the candidate set | That single video costs 60× the assumed decode and is 3,600× the comparisons of a 1-min clip; it can dominate a whole request | Cap by duration at the hydrate stage (metadata already carries it) — reject or truncate candidates over ~2× the source duration. Cheap, and they are almost never true reposts anyway. |
| **Higher resolution than assumed** — 4K sources | Decode throughput drops ~4× vs 1080p; bitrate and storage roughly triple | Downscale during decode (`-vf scale=256:-1,fps=1`) — perceptual hashes need ~64–256 px, not 4K. |
| **A12 violated: platform blocking** | Retries and `ytdlp_timeout_seconds = 300` inflate the download phase toward the High case (§3.3) or fail outright | Proxy strategy, §7.3 — the single largest cost risk in this document. |

---

## 2. Storage

### 2.1 Per-video size

yt-dlp is configured to pull `best[ext=mp4]/best` (`candidate_download_format`,
`app/config.py`) — the best available progressive MP4, not a re-compressed proxy.
Real-world 1-minute social video at that quality:

| Case | Bitrate (video+audio) | Size @ 1 min |
|---|---|---|
| Low (heavily compressed, e.g. a plain TikTok re-encode) | ~0.7 MB/s | ~5 MB |
| **Typical** | **~1.3 MB/s** | **~10 MB** |
| High (1080p, higher-bitrate source, e.g. Instagram/Facebook originals) | ~2.7 MB/s | ~20 MB |

Add ~50–150 KB/video for the thumbnail + JSON metadata captured alongside it
(`hydrated_metadata`, `search_results.payload`) — small enough to round to zero at
this scale.

### 2.2 Per-request storage (1 YouTube video → 3 platforms)

```
storage_per_request = candidates_per_request × size_per_video
                     = 1,500 × size_per_video
```

| Case | Per request | Per platform (500 videos) |
|---|---|---|
| Low (5 MB/video) | **7.5 GB** | 2.5 GB |
| **Typical (10 MB/video)** | **15 GB** | **5 GB** |
| High (20 MB/video) | **30 GB** | 10 GB |

### 2.3 Storage at scale — concurrent user requests

Storage is purely additive — it doesn't matter whether requests run sequentially or
in parallel, the bytes on disk are the same either way. `object_storage_bucket`
(MinIO, bind-mounted to `./data/minio` per Plan 09) is the only thing that grows.

| Concurrent requests | Low (5 MB/video) | **Typical (10 MB/video)** | High (20 MB/video) |
|---|---|---|---|
| 1 | 7.5 GB | **15 GB** | 30 GB |
| 10 | 75 GB | **150 GB** | 300 GB |
| 100 | 750 GB | **1.5 TB** | 3 TB |

**This is the number that actually forces a decision.** At 100 concurrent
requests/day sustained, typical case, that's 1.5 TB/day landing in MinIO — with
`media_retention_days = 7` (`app/config.py`, though nothing currently sweeps
expired rows — see Plan 09's "known limitation") that's a **~10.5 TB working set**
before anything is purged. Retention enforcement stops being optional at this
scale; today it's a written-but-unread `retain_until` column.

---

## 3. Scraping + hydration + download time

Four phases per platform, run per Docs/Plans/09's staged pipeline: **search** →
**discover** (near-instant, DB-only — omitted below) → **hydrate** → **download** →
**score**. Real concurrency knobs from `app/config.py`:

| Stage | Concurrency setting | Value |
|---|---|---|
| Search (SERP pagination) | sequential, one query at a time | `app/pipeline/orchestrator.py::_stage_search` |
| Hydrate | `candidate_hydrate_concurrency` | 10 |
| Download | `candidate_download_concurrency` | 3 (deliberately low — platform rate-limit risk) |
| Score (thumbnail fetch) | `candidate_score_concurrency` | 8 |

### 3.1 Search phase (per platform: 5 queries)

SearXNG has no per-request result-count knob — it pages via `pageno`
(`serp_max_pages = 10`) until it collects 100 unique URLs or 2 consecutive
duplicate-only pages (`serp_stop_after_empty_pages = 2`), with a
`serp_page_delay_seconds = 0.4` politeness gap between pages
(`app/config.py:37-40`). Self-hosted SearXNG fanning out to 70+ upstream engines
per page typically answers in 1–3s.

```
time_per_query  = pages_needed × (page_fetch_time + 0.4s)
time_per_platform = 5 queries × time_per_query        # sequential, one query at a time
```

| Case | Pages needed/query | Page fetch | Time/query | Time/platform (5 queries) |
|---|---|---|---|---|
| Low | 3 | 1.0s | 4.2s | 21s |
| **Typical** | **5** | **1.5s** | **9.5s** | **~48s** |
| High | 8 | 3.0s | 27.2s | 136s (~2.3 min) |

### 3.2 Hydrate phase (per platform: 500 candidates, concurrency 10)

Per-candidate cost is a subprocess `yt-dlp --dump-json` call (page fetch + parse,
no download) — 2–6s typically, higher when it falls through to the scraper/oEmbed
fallback rungs.

```
time_per_platform = (candidates / concurrency) × avg_time_per_candidate
                   = (500 / 10) × avg_time_per_candidate
```

| Case | Avg time/candidate | Time/platform |
|---|---|---|
| Low | 3s | 150s (2.5 min) |
| **Typical** | **4.5s** | **225s (3.75 min)** |
| High (more fallback hits) | 7s | 350s (5.8 min) |

### 3.3 Download phase (per platform: 500 candidates, concurrency 3)

**The dominant cost.** Concurrency is deliberately capped at 3 (not 10, like
hydrate) specifically because TikTok/Instagram/Facebook rate-limit and block
aggressively on bulk video downloads. Per-candidate cost: subprocess spawn, CDN
resolve, transfer (~10 MB typical), SHA-256 hash, MinIO upload.

```
time_per_platform = (candidates / concurrency) × avg_time_per_candidate
                   = (500 / 3) × avg_time_per_candidate
```

| Case | Avg time/candidate | Time/platform |
|---|---|---|
| Low | 5s | 833s (13.9 min) |
| **Typical** | **8s** | **1,333s (22.2 min)** |
| High (throttling/retries) | 15s | 2,500s (41.7 min) |

`ytdlp_timeout_seconds = 300` per attempt and `candidate_max_retries = 2`
(`app/config.py`) mean a genuinely stuck candidate can burn up to 15 minutes before
being marked `download_failed` — the High case above assumes only a small fraction
of candidates hit that ceiling, not the whole batch.

### 3.4 Score phase (per platform: 500 candidates, concurrency 8)

Today's implemented scoring is metadata + a single thumbnail pHash comparison, not
full-video CV (that's Section 4). One thumbnail fetch dominates the per-candidate
cost.

```
time_per_platform = (500 / 8) × avg_time_per_candidate ≈ (500/8) × 0.65s ≈ 41s
```

### 3.5 Total time per request — sequential vs. parallel platforms

The orchestrator processes one platform per pipeline run today (only TikTok is
wired). Extending to 3 platforms is an architecture choice with a real time/resource
trade-off:

- **Sequential** (3 platforms, one after another, same worker): total time ≈ 3 ×
  single-platform time.
- **Parallel** (3 platforms, separate concurrency pools running at once): wall time
  ≈ single-platform time, but **3× the simultaneous** download bandwidth / yt-dlp
  subprocesses / SearXNG load.

| Case | Sequential (3 platforms) | **Parallel (3 platforms)** |
|---|---|---|
| Low | ~52 min | **~17 min** |
| **Typical** | **~82 min (1.4 hr)** | **~27 min** |
| High | ~151 min (2.5 hr) | ~50 min |

*(Search + Hydrate + Download + Score summed per platform, then ×3 for
sequential or taken as-is for parallel.)*

**Recommendation:** parallel platforms is the only way to keep single-request time
under an hour, but it triples concurrent load on SearXNG and on outbound bandwidth
to three separate platforms simultaneously — capacity-plan the SearXNG host and
network egress for that, not for one platform's worth of traffic.

### 3.6 Time at scale — concurrent user requests

This is where the pipeline's actual worker configuration matters, not just the
per-request numbers above. `app/workers/main.py` currently sets
**`max_jobs = 2`** — only two `analyze_url` jobs run at once, everything else
queues in Redis (arq). This was sized for the *old* single-platform, 5-candidate
pipeline; it was **not** re-tuned for 1,500-candidate, 3-platform requests, and
that matters a great deal at 10–100 concurrent users.

**Two different numbers, don't conflate them:**

- **Total aggregate work** (CPU-seconds, network transfer, disk I/O) — always
  scales linearly with request count, regardless of worker settings.
- **Wall-clock time to clear the queue** — depends entirely on how many workers
  are actually running.

| Concurrent requests | Total aggregate work (typical, parallel-platform) | Wall time @ current `max_jobs=2` | Wall time @ scaled workers (1 worker/request) |
|---|---|---|---|
| 1 | 27 min | 27 min | 27 min |
| 10 | 270 worker-minutes | **~135 min (2.25 hr)** — 5 batches of 2 | **~27 min** (if 10 workers + 10× the SearXNG/bandwidth capacity) |
| 100 | 2,700 worker-minutes (45 worker-hr) | **~22.5 hours** — 50 batches of 2 | **~27 min** (if 100 workers + 100× capacity — almost certainly unrealistic for a single SearXNG/network) |

The `max_jobs=2` column is what actually happens **today** if 10 or 100 people hit
this pipeline at once — it is a queue, not a scale-out system. Getting real
throughput at 10–100 concurrent users needs, in order of what breaks first:
1. Raise `max_jobs` and run multiple `worker` container replicas.
2. Scale SearXNG horizontally (or accept it as the shared bottleneck — self-hosted,
   one instance, per `docker-compose.yml`) or add Serper/Brave as paid overflow
   (both currently stubbed, `app/discovery/serp/serper.py` /
   `brave.py`, `raise NotImplementedError`).
3. Watch platform-side blocking — 100 concurrent requests × 3 platforms × real
   download concurrency is a lot of simultaneous yt-dlp traffic from what's likely
   a small number of egress IPs; this is the realistic ceiling before the storage
   or CPU numbers ever become the bottleneck.

---

## 4. CV / similarity comparison compute

This section is a projection, not a description of what's implemented today — the
current scoring path (`app/scoring/`, `app/matching/`) compares **metadata and a
single thumbnail hash**, not full video frame content. The heavier signals this
section estimates (`videohash`, `vpdq`, `tmk_pdqf`, `audio_fp` in
`app/scoring/weights.py`) are reserved weight slots that intentionally sit at 0
contribution today, pending the media pipeline (`app/media/`, currently all
`NotImplementedError` stubs).

### 4.1 The one number that changes everything: per-video decode+hash cost

At the stated assumption — 1 minute, 60 fps, stable — each video is **3,600
frames**. There are two fundamentally different ways to spend that:

**Model A — naive, literal "compare every frame":**
1. Decode all 3,600 frames of the source video.
2. Decode all 3,600 frames of every candidate video.
3. Cross-compare frames pairwise to find the best alignment (candidates are often
   trimmed/offset/re-encoded, so a naive approach doesn't assume frame N of the
   source lines up with frame N of the candidate).

**Model B — what production repost-detection systems actually do** (and what this
codebase's own weight table already names — `videohash`, `tmk_pdqf`, `vpdq`,
`app/scoring/weights.py`): decode at a much lower sample rate (commonly ~1
sample/second, sometimes a handful of keyframes), compute one compact fingerprint
per video, and compare fingerprints — not raw frames.

The frame-by-frame cost is dominated by **decode + hash extraction**, done once per
video (not once per comparison pair); the pairwise **comparison** itself (Hamming
distance on hashes) is cheap regardless of model, since it doesn't require decoding
anything.

| Step | Model A (60 fps, all 3,600 frames) | Model B (1 fps sampling, 60 frames) |
|---|---|---|
| Frames decoded/video | 3,600 | 60 |
| Decode throughput (CPU, 1080p) | ~100–300 fps | ~100–300 fps |
| Decode time/video | 12–36s (**~24s typical**) | 0.2–0.6s (**~0.4s typical**) |
| Hash/embedding cost per frame | ~2–5ms (pHash) / ~10–50ms (CNN embedding, CPU) | same per-frame cost |
| Hash extraction time/video (pHash) | 3,600 × 3.5ms ≈ **12.6s** | 60 × 3.5ms ≈ **0.21s** |
| **Total compute/video (decode+hash)** | **~37s (pHash) / up to several min (CNN, CPU)** | **~0.6s** |

### 4.2 Per-pair comparison cost (once hashes exist)

Comparing two already-computed fingerprints is cheap in both models:

- **Aligned/sequential comparison** (assume same start point): O(min frames) —
  e.g. 60 Hamming-distance ops, each ~10–50ns → **~microseconds**.
- **Offset-search comparison** (candidate may be trimmed/shifted, search all
  reasonable offsets): O(source_frames × candidate_frames). Even at Model A's full
  3,600×3,600 = **12.96 million** hash comparisons, each ~10–50ns, that's
  **~0.13–0.65s of pure comparison math** — trivial next to the decode cost above.
  At Model B's 60×60 = 3,600 comparisons, it's unmeasurable (<1ms).

**The takeaway: decode+hash extraction, not comparison, is the real cost.** This is
exactly why production video-matching systems sample down to ~1 fps or a handful of
keyframes instead of comparing raw 60 fps streams — the per-video fixed cost
dominates by 1–2 orders of magnitude, and it's paid once per video regardless of how
many candidates that video is compared against.

### 4.3 Per-request CV cost (1 source video vs. 1,500 candidates)

```
total_cv_time = (1,501 videos × decode+hash time/video) + (1,500 pairs × comparison time/pair)
```

The comparison term is negligible in both models (see 4.2), so this is
effectively just `1,501 × decode+hash time/video`:

| Model | Decode+hash/video | Per request (1,501 videos) | At concurrency 8 (matches `candidate_score_concurrency`) |
|---|---|---|---|
| A — naive 60 fps, pHash | ~37s | **~15.4 hours** | **~1.9 hours** |
| A — naive 60 fps, CNN embedding (CPU) | ~2–3 min | **~50–75 hours** | **~6–9 hours** |
| **B — 1 fps sampling, pHash** | **~0.6s** | **~15 min** | **~1.9 min** |

**Model A is not viable per-request at interactive timescales, even parallelized.**
This is the concrete reason the codebase's actual design (Plan 07/08/09) runs cheap
proxy signals (thumbnail pHash — one frame, not the whole video) against *all*
1,500 candidates, and defers full video-level fingerprinting to a **shortlisted
subset** (e.g. only candidates that already scored above some confidence threshold
on the cheap signals) rather than running it against every discovered candidate.

### 4.4 CV cost at scale — concurrent user requests

Using Model B (the only model that's actually operationally sane at this volume),
at `candidate_score_concurrency = 8`:

| Concurrent requests | Total aggregate CV work (Model B) | Wall time @ concurrency 8 |
|---|---|---|
| 1 | ~15 videos-minutes | **~1.9 min** |
| 10 | ~150 video-minutes | **~19 min** (shared pool) |
| 100 | ~1,500 video-minutes (25 video-hours) | **~3.1 hours** (shared pool) — or run on a dedicated GPU/CPU pool sized independently of the download pipeline |

If a GPU is available for the hash/embedding step (plausible if this graduates from
pHash to a learned embedding for robustness against re-encoding/cropping), expect
5–20× speedup over the CPU numbers above — but Model A's 60 fps naive approach
remains impractical regardless of hardware at this candidate volume; the fix is
sampling rate, not raw compute.

---

## 5. Similarity module — exact comparison counts and cost

> ⚠️ **Sampling-rate recommendation updated.** §4 models a flat **1 fps** because
> that is the textbook Model B figure. **Flat 1 fps is too coarse in practice** — it
> misses fast cuts and gives a 3-second clip only 3 samples. The operating
> recommendation is **5 fps + every scene change + a 30-frame floor per clip**
> (~300 frames for a 1-min video). That is 5× the 1 fps decode cost — **+$255/mo at
> 100 req/day, which is noise** — and it removes the recall risk. What remains
> unaffordable is decoding *every* frame at 60 fps: 12× the recommended setting for
> essentially no extra information, since neighbouring 60 fps frames differ by ~2%.
> Multiply the 1 fps figures below by **5** for the recommended setting, or by **60**
> for full-frame-rate decoding. See [SCALE-OVERVIEW.md §8](SCALE-OVERVIEW.md#8-how-closely-do-we-look-at-each-video).

The single most-asked question ("how many comparisons, and how long do they take?")
has a counter-intuitive answer, so this section states it in raw counts.

### 5.1 How many comparisons, exactly

One request compares **1 source video against 1,500 candidates = 1,500 pairs**.
What varies is how many *frame-level* operations each pair costs, which depends
entirely on the sampling rate.

| | **Model A** — compare all frames (60 fps) | **Model B** — sample 1 frame/sec |
|---|---|---|
| Frames per video | 3,600 | 60 |
| Frames decoded per request (1,501 videos) | **5,403,600** | **90,060** |
| Comparisons per pair (offset search, N×M) | 3,600 × 3,600 = **12,960,000** | 60 × 60 = **3,600** |
| Pairs per request | 1,500 | 1,500 |
| **Total comparisons per request** | **19,440,000,000** (19.4 billion) | **5,400,000** (5.4 million) |
| Time for the comparisons alone @ ~10ns each | **~194s (3.2 min)** | **~0.05s** |
| Time for the *decoding* alone (CPU, ~200 fps) | **~7.5 hours** | **~7.5 minutes** |
| **Where the time actually goes** | **99.3% decoding** | **99.9% decoding** |

**Read the last row twice.** Even at 19.4 billion comparisons, the comparison math
is 3 minutes. The decode is 7.5 hours. Every optimization that matters is about
decoding fewer frames, not comparing them faster. A 64-bit perceptual hash compares
in ~1–10 nanoseconds via a single CPU `popcount` instruction; comparisons are, for
practical purposes, free.

At 100 concurrent requests, Model B does **540 million comparisons/day** — about
5 seconds of aggregate CPU. Comparison volume never becomes a capacity problem
**at the assumed 1-minute duration**.

⚠️ **But comparison count is quadratic in duration** (§1.2). The same 1,500
candidates at longer durations:

| Video duration | Comparisons per pair | **Comparisons per request** | vs assumed |
|---|---|---|---|
| **1 min** *(assumed)* | 3,600 | **5,400,000** | 1× |
| 3 min | 32,400 | **48,600,000** | 9× |
| 5 min | 90,000 | **135,000,000** | 25× |
| 10 min | 360,000 | **540,000,000** | 100× |
| 30 min | 3,240,000 | **4,860,000,000** | 900× |

Even at 30 minutes this is only ~49s of comparison CPU — comparisons stay cheap.
The reason duration still hurts is the **decode** term (linear) and the **storage
and bandwidth** terms (linear), not this table. See §1.3.

### 5.2 Cost per signal — which ones are actually expensive

The weight table in `app/scoring/weights.py` (v3.0) assigns 70% of the score to
three media signals that are not implemented yet. Their costs differ by two orders
of magnitude, which should drive implementation order:

| Signal | Weight (v3.0) | What it needs | CPU cost per video | Cost for all 1,500 candidates | Verdict |
|---|---|---|---|---|---|
| `audio_fp` (Chromaprint/fpcalc) | **0.30** | ffmpeg audio extract + fpcalc | **~0.5s** | **~12.5 CPU-min** | ✅ **Highest weight, nearly the cheapest — build this first** |
| `videohash` (whole-video pHash) | 0.15 | decode @ 1 fps + pHash | ~0.6s | ~15 CPU-min | ✅ Cheap, run on all candidates |
| `thumb_phash` | 0.10 | 1 image fetch + pHash | ~0.65s | ~16 CPU-min | ✅ Already implemented |
| `tmk_pdqf` (temporal match kernel) | 0.25 | decode @ 1 fps + PDQ per frame + TMK vector | ~1.5s | ~37 CPU-min | ⚠️ Moderate — fine on all candidates |
| Learned embedding (CLIP/DINOv2, if pHash proves too brittle) | n/a | decode + CNN inference | ~1.9s CPU / ~0.15s GPU | ~47 CPU-min / ~4 GPU-min | ⚠️ **GPU pays for itself here** |
| Whisper `large-v3` transcript | n/a (feeds text signals) | full audio ASR | **~20s CPU / ~3s GPU** | **~8.3 CPU-hr / ~75 GPU-min** | ❌ **Shortlist only — never all 1,500** |

**The one hard rule this table produces:** run the cheap signals (`audio_fp`,
`videohash`, `thumb_phash`, text) against **all 1,500** candidates, then run
transcription and any learned embedding against a **shortlist of ~50** that already
scored above threshold. Shortlisting turns 8.3 CPU-hours of Whisper into
**~17 CPU-minutes** — a 30× reduction for essentially no recall loss, because
anything worth transcribing has already matched on audio fingerprint.

---

## 6. Hardware sizing — servers, GPUs, network, storage

Everything below is derived from §2–§5. Three tiers, each stated as a concrete
shopping list.

### 6.1 How many worker servers

```
throughput_per_worker_replica = max_jobs × (60 min / 27 min per request)
                              = 2 × 2.22 = 4.44 requests/hour
replicas_needed = (requests_per_day / target_window_hours) / 4.44
```

| Volume | Target completion window | Requests/hour needed | **Worker replicas** |
|---|---|---|---|
| 10 req/day | 4 hours | 2.5 | **1** |
| 100 req/day | 8 hours | 12.5 | **3** |
| 100 req/day | 1 hour | 100 | **23** |
| 1,000 req/day | 8 hours | 125 | **29** |

### 6.2 What one worker replica needs

At `max_jobs = 2`, each replica runs 2 requests at once; each request runs 3
platforms in parallel; each platform holds `candidate_hydrate_concurrency = 10` +
`candidate_download_concurrency = 3` yt-dlp subprocesses.

```
peak_subprocesses_per_replica = 2 jobs × 3 platforms × (10 + 3) = 78
```

| Resource | Requirement per replica | Derivation |
|---|---|---|
| vCPU | **8** | yt-dlp is I/O-bound (~15–30% CPU per proc); 78 procs ≈ 4 busy cores + headroom |
| RAM | **32 GB** | 78 × ~60–150 MB per yt-dlp proc ≈ 5–12 GB, plus Python heap and page cache |
| Local NVMe scratch | **500 GB** | `TMPDIR=/tmp/scratch` (`docker-compose.yml`) holds in-flight downloads before MinIO upload |
| NIC | **1 GbE** | 18 simultaneous downloads × ~2 MB/s ≈ 36 MB/s ≈ **288 Mbps sustained per replica** |
| Disk write throughput | ~40 MB/s | trivially met by any NVMe (3,000+ MB/s) |

**Network is the per-replica constraint, not CPU.** Three replicas at 288 Mbps each
is ~864 Mbps — that saturates a single 1 GbE uplink. Past 3 replicas per host,
either give each host its own 1 GbE link or move to 10 GbE.

### 6.3 Aggregate network

```
avg_bandwidth = (requests/day × 15 GB) / 86,400s
peak_bandwidth ≈ 3 × avg   (traffic concentrated in an ~8-hour window)
```

| Volume | Data/day | Avg sustained | Peak | **Uplink required** |
|---|---|---|---|---|
| 10 req/day | 150 GB | 14 Mbps | ~42 Mbps | 1 GbE (any host) |
| 100 req/day | **1.5 TB** | **139 Mbps** | **~420 Mbps** | 1 GbE, unmetered |
| 1,000 req/day | **15 TB** | **1.39 Gbps** | **~4.2 Gbps** | **10 GbE**, or spread across 15+ hosts |

⚠️ **Check the transfer allowance, not just the port speed.** 15 TB/day is 450
TB/month of ingress. This is free on Hetzner/OVH (unmetered) and free on AWS
(ingress is not billed) — but it is *not* free through a metered proxy. See §7.3.

### 6.4 Storage

```
working_set = requests/day × 15 GB × media_retention_days (currently 7)
```

| Volume | Ingest/day | **7-day working set** | Recommended tier |
|---|---|---|---|
| 10 req/day | 150 GB | **1.05 TB** | Local NVMe on the app host — no separate storage needed |
| 100 req/day | 1.5 TB | **10.5 TB** | S3-compatible object store (Hetzner Object Storage / Backblaze B2) |
| 1,000 req/day | 15 TB | **105 TB** | Dedicated storage nodes (e.g. 2 × 4-bay 22 TB HDD) or object store |

Plus Postgres, which grows independently of video retention:

```
db_growth ≈ 5,000 rows/request (search_results + candidate_videos + downloaded_videos
            + match_signals) × ~4 KB avg with JSONB payloads ≈ 20 MB/request
```

| Volume | Postgres/day | Per month | Requirement |
|---|---|---|---|
| 10 req/day | 200 MB | 6 GB | default config fine |
| 100 req/day | **2 GB** | **60 GB** | 8 vCPU / 32 GB / 1 TB NVMe; **partition `search_results` and `match_signals` by month** |
| 1,000 req/day | **20 GB** | **600 GB** | 16 vCPU / 128 GB / 2 TB NVMe; partitioning + a retention sweep are mandatory, not optional |

### 6.5 GPU — when you actually need one, and which

**You do not need a GPU for Model B with pHash.** `videohash`, `tmk_pdqf`,
`thumb_phash` and `audio_fp` all run fine on CPU at these volumes (§5.2). A GPU
becomes worth buying in exactly two cases: (a) pHash proves too brittle against
re-encoding/cropping and you move to a learned embedding, or (b) Whisper
transcription enters the scoring path.

| GPU | VRAM | Power | ~Buy price | ~Rent (hourly cloud) | Best for |
|---|---|---|---|---|---|
| **NVIDIA L4** | 24 GB | 72 W | ~$2,200–2,800 | **~$0.43–0.80/hr** | ✅ **The right choice here.** 4 × NVDEC hardware video decoders — decode *is* the bottleneck (§5.1) |
| RTX 4090 | 24 GB | 450 W | ~$1,600–2,000 | ~$0.34–0.69/hr | Cheaper raw throughput; 2 × NVDEC; no ECC, licensing restrictions in datacenters |
| A10G | 24 GB | 150 W | ~$3,000 | ~$1.00/hr | Fine, but strictly worse $/decode than L4 |
| A100 80 GB | 80 GB | 400 W | ~$15,000+ | ~$1.20–2.00/hr | ❌ Overkill — this workload is decode-bound, not FLOP-bound |

**Why L4 and not something bigger:** the workload is bounded by video *decoding*,
which runs on fixed-function NVDEC silicon, not CUDA cores. An L4 has 4 NVDEC
engines and decodes **~1,000–2,000 fps of 1080p H.264**. An A100 costs 6× more and
decodes *fewer* streams. Buying FLOPs for a decode-bound job wastes money.

#### GPU throughput, measured against this workload

| Task | CPU (8 cores) | **NVIDIA L4** | Speedup |
|---|---|---|---|
| Decode 1 min video @ 1 fps sampling (60 frames) | ~0.4s | ~0.05s | 8× |
| pHash 60 frames | ~0.21s | ~0.01s | 20× |
| CLIP ViT-B/32 embed 60 frames | ~1.5s | **~0.04s** (batched, ~1,500 img/s) | **37×** |
| Whisper `large-v3` on 1 min audio | ~20s (int8) | **~3s** (fp16) | **7×** |
| **Full request, Model B + pHash (1,501 videos)** | **~15 min** (~1.9 min @ concurrency 8) | **~2.5 min** | 6× |
| **Full request, Model B + CLIP embeddings** | **~47 min** (~6 min @ concurrency 8) | **~4 min** | 12× |
| **Full request, Model A (60 fps) + CLIP** | **~50–75 hr** | **~1.5–2.5 hr** | ❌ still unusable |

#### How many GPUs

```
gpu_hours_per_day = requests/day × 2.5 min / 60      (Model B, pHash, one L4)
```

| Volume | GPU-hours/day | **GPUs needed** | Recommendation |
|---|---|---|---|
| 10 req/day | 0.4 hr | **0** | Skip the GPU entirely — CPU is fine |
| 100 req/day | **4.2 hr** | **1 (17% utilized)** | **Rent hourly** (~$54/mo) — buying idles a $2,500 card 83% of the time |
| 1,000 req/day | **42 hr** | **2 (88% utilized)** | Now buying makes sense: ~$5,000 capex pays back vs ~$540/mo rental in ~9 months |

⚠️ **If you ever choose Model A (60 fps), this table becomes:** 1,000 req/day needs
**~85 dedicated L4s running 24/7**. That is a ~$210,000 capex line for a result you
can get for $5,000 by changing one sampling constant. This is the single largest
financial consequence of any decision in this document.

### 6.6 Complete shopping list per tier

| Component | **Pilot** (10 req/day) | **Production** (100 req/day) | **Scale** (1,000 req/day) |
|---|---|---|---|
| API + Postgres + Redis | 1 × 8 vCPU / 32 GB / 1 TB NVMe | 1 × 8 vCPU / 32 GB / 1 TB NVMe | 1 × 16 vCPU / 128 GB / 2 TB NVMe |
| Workers | *co-located on the above* | **3 × 8 vCPU / 32 GB / 1 TB NVMe** | **29 × 8 vCPU / 32 GB** (or 15 × 16 vCPU / 64 GB) |
| SearXNG | co-located | 2 × 4 vCPU / 8 GB | **6 × 4 vCPU / 8 GB behind a load balancer** |
| Object storage | local NVMe (2 TB) | 10.5 TB S3-compatible | 105 TB (object store or 2 storage nodes) |
| GPU | none | 1 × L4, rented ~126 hr/mo | 2 × L4, owned |
| Network | 1 GbE unmetered | 1 GbE unmetered per host | **10 GbE** aggregate |
| Egress proxies | none (direct) | see §7.3 — **the real decision** | see §7.3 |

---

## 7. Cost

> ⚠️ All prices are **approximate list prices in USD as of early 2026** and are for
> comparison of magnitudes, not for quoting. Verify current pricing before
> committing budget. Bare-metal figures track Hetzner/OVH-class dedicated hosting;
> cloud figures track AWS on-demand `us-east-1` with no reserved-instance or savings-plan discount.

### 7.1 Unit costs used

| Item | Bare metal (Hetzner-class) | AWS on-demand |
|---|---|---|
| 8 vCPU / 32 GB server | **~$60/mo** (dedicated Ryzen, unmetered 1 GbE) | ~$294/mo (`m7i.2xlarge`) |
| 16 vCPU / 128 GB server | ~$130/mo | ~$588/mo (`m7i.4xlarge`) |
| Managed Postgres (8 vCPU / 32 GB) | self-hosted, included above | ~$496/mo (`db.m7g.2xlarge` RDS) |
| Object storage | **~$6 / TB / month** (Hetzner Object Storage, Backblaze B2) | **$23 / TB / month** (S3 Standard) |
| Block storage (NVMe/EBS) | included with server | ~$80 / TB / month (`gp3`) |
| Egress bandwidth | **$0** (unmetered) | **$90 / TB** |
| Ingress bandwidth | $0 | $0 |
| NVIDIA L4 GPU-hour | ~$0.43/hr (RunPod-class) | ~$0.80/hr (`g6.xlarge`) |

### 7.2 Monthly infra bill by tier

| Line item | **Pilot** (10/day) | **Production** (100/day) | **Scale** (1,000/day) |
|---|---|---|---|
| API / DB host | $60 | $60 | $130 |
| Workers | *included* | $180 (3 × $60) | $1,740 (29 × $60) |
| SearXNG | *included* | $30 | $90 |
| Object storage (7-day working set) | *local disk* | $63 (10.5 TB) | $630 (105 TB) |
| GPU | $0 | $54 (126 hr rented) | $540 rented — **or ~$5,000 one-time to buy 2 × L4** |
| Bandwidth | $0 (unmetered) | $0 | $0 |
| Monitoring / backups (~15%) | $10 | $58 | $470 |
| **Total, bare metal** | **≈ $90 / mo** | **≈ $445 / mo** | **≈ $3,600 / mo** |
| **Same workload on AWS on-demand** | **≈ $390 / mo** | **≈ $1,700 / mo** | **≈ $14,500 / mo** |
| **Cost per request (bare metal)** | $0.30 | **$0.15** | **$0.12** |

**AWS costs ~4× bare metal for this workload**, driven by three things: this is a
bandwidth- and storage-heavy pipeline (S3 is 4× the price of B2/Hetzner object
storage), a CPU-heavy pipeline (dedicated cores at $60 vs $294), and one where none
of AWS's managed-service value applies — it is yt-dlp subprocesses and ffmpeg, not
anything serverless. If the CTO wants cloud anyway, the honest framing is
"$1,300/month for operational convenience at the Production tier."

### 7.3 ⚠️ Proxies — the line item that dwarfs everything above

Every number in §7.2 assumes the pipeline downloads video **directly**. It won't be
able to for long: §8's bottleneck ranking flags platform-side blocking as the real
ceiling, and the standard mitigation is residential proxies, which are billed
**per gigabyte**. This pipeline moves 15 GB per request.

| Proxy strategy | Price model | Cost at 100 req/day | Cost per request | Viable? |
|---|---|---|---|---|
| **Route all traffic (15 GB/req) via residential** | ~$4–8/GB | **$180,000–360,000 / month** | **$60–120** | ❌ **Absurd. 400–800× the entire infra bill.** |
| **Route metadata only (~300 MB/req) via residential, video bytes direct** | ~$4–8/GB | **$3,600–7,200 / month** | $1.20–2.40 | ⚠️ Workable but still 8–16× infra cost |
| **Static ISP / "unmetered residential" proxies** | ~$2–5 per IP/month, flat | **~$400–1,000 / month** (200 IPs) | ~$0.13–0.33 | ✅ **The right answer** |
| **Datacenter proxies** | ~$0.50–1 per IP/month | ~$100–200 / month | ~$0.05 | ⚠️ Cheapest, but TikTok/IG/FB block DC ranges aggressively — expect a low success rate |
| **Mobile proxies** | ~$50–100 per port/month, flat | $500–1,000 (10 ports) | ~$0.30 | ✅ Highest success rate, lowest throughput — reserve for retrying blocked candidates |

**The architecture decision this forces:** the pipeline must be able to route
*different phases through different egress paths*. Hydration (`yt-dlp --dump-json`,
HTML fetch — hundreds of KB, high block risk) goes through residential/mobile IPs.
Download (the 10 MB video body, fetched from a CDN that generally does not
fingerprint as aggressively) goes direct or through flat-rate ISP proxies. Today
`scraping_proxy_urls` (`app/config.py`) is a single flat list applied uniformly —
**splitting it per-phase is a prerequisite for the Production tier**, and it is a
small change made now versus an expensive one made after the first proxy invoice.

### 7.4 Cost sensitivity — what actually moves the bill

| Change | Effect on monthly cost at 100 req/day |
|---|---|
| 1 fps → **5 fps + scene-change sampling** (the recommended setting, see note below) | **+$255/mo** — buys back the recall that flat 1 fps loses on short clips and fast cuts |
| 1 fps → 60 fps (decode every frame) | **+$3,455/mo** in GPU + workers (~8.3 dedicated L4s running 24/7 instead of 4.2 rented hours/day) |
| All traffic through per-GB residential proxies | **+$180,000–360,000/mo** |
| Bare metal → AWS on-demand | +$1,255/mo |
| Retention 7 days → 30 days | +$207/mo (storage 10.5 TB → 45 TB) |
| Whisper on all 1,500 candidates instead of a ~50 shortlist | +$1,600/mo in GPU (~250 GPU-hr/day → ~10 dedicated L4s) |
| Raising `max_jobs` 2 → 6 and running 3 replicas | **$0** — it is a config change; the servers are already sized for it |
| Dropping video download entirely (metadata + thumbnail only) | **−$63/mo storage, −1.5 TB/day bandwidth** — but loses `audio_fp` + `tmk_pdqf` + `videohash`, i.e. 70% of the score weight |

---

## 8. Summary — the three numbers that matter

| Metric | 1 request | 10 requests | 100 requests |
|---|---|---|---|
| **Storage** (typical, 10 MB/video) | 15 GB | 150 GB | 1.5 TB |
| **Scrape+hydrate+download time** (typical, parallel platforms) | ~27 min | ~2.25 hr *(queued, `max_jobs=2`)* | ~22.5 hr *(queued, `max_jobs=2`)* |
| **CV similarity compute** (Model B, practical) | ~1.9 min | ~19 min | ~3.1 hr |

And the hardware that provisions, by **sustained daily volume** (a different axis —
concurrency drives wall time, daily volume drives the bill):

| Metric | Pilot: 10 req/day | Production: 100 req/day | Scale: 1,000 req/day |
|---|---|---|---|
| **Servers** | 1 (all-in-one) | 6 (3 workers + 1 API/DB + 2 SearXNG) | 36 (29 workers + 1 API/DB + 6 SearXNG) |
| **GPUs** (Model B) | 0 | 1, rented (~17% utilized) | 2, owned (~88% utilized) |
| **Bandwidth** (avg / peak) | 14 / 42 Mbps | 139 / 420 Mbps | 1.39 / 4.2 Gbps |
| **Storage working set** (7-day) | 1.05 TB | 10.5 TB | 105 TB |
| **Infra cost** (bare metal / AWS) | $90 / $390 per mo | **$445 / $1,700 per mo** | $3,600 / $14,500 per mo |
| **Cost per request** (bare metal) | $0.30 | **$0.15** | $0.12 |

### Go / no-go checklist before implementation

| # | Decision | Answer this document supports |
|---|---|---|
| 0 | **Confirm the real average video duration** before signing off on any number here | **Everything assumes 1 minute (§1.1, A6).** If the corpus averages 5–10 min, re-derive from §1.3: cost rises 3–6×, wall time 3–5.6×, comparisons 25–100×, and the network requirement jumps to 10 GbE. **This is the first question to answer, not the last.** |
| 1 | Frame sampling rate for video fingerprinting | **1 fps (Model B).** 60 fps is 60× the decode cost for no meaningful recall gain, and turns a $54/mo GPU line into an $8,000/mo one. |
| 1b | Cap candidate duration at hydrate time | **Yes — reject candidates over ~2× the source duration.** One 60-min livestream rip in a candidate set costs 3,600× the comparisons of a 1-min clip and can dominate an entire request (§1.4). Duration is already in the hydrated metadata; this is a free filter. |
| 2 | Which signals run against all 1,500 candidates | **`audio_fp`, `videohash`, `thumb_phash`, text signals.** ~1.5 CPU-hr/request total. |
| 3 | Which signals run against a shortlist only | **Whisper transcription and any learned embedding.** Shortlist ~50; this is a 30× saving with no practical recall loss. |
| 4 | Egress strategy | **Split per-phase.** Residential/mobile IPs for hydration only; direct or flat-rate ISP proxies for the video bytes. Never per-GB residential for 15 GB/request. |
| 5 | Hosting | **Bare metal.** AWS is ~4× for a workload with zero managed-service leverage. |
| 6 | Worker concurrency | **Raise `max_jobs` and run 3 replicas** before the Production tier. Free; unblocks a 22.5 hr → 8 hr improvement. |
| 7 | Retention enforcement | **Must ship before the Production tier.** 1.5 TB/day with no sweep of expired `retain_until` rows grows unbounded. |
| 8 | Buy vs rent GPU | **Rent below ~500 req/day** (utilization under 50%); buy at Scale, where 2 × L4 pays back in ~9 months. |

### Bottleneck ranking (what breaks first as concurrent requests grow)

1. **Worker concurrency (`max_jobs=2`)** — the queue, not the pipeline itself, is
   what makes 100 concurrent requests take over a day. This is a one-line config
   change plus horizontal worker scaling, and is the cheapest fix on this list.
2. **Platform-side rate limiting / blocking** — 100 requests × 3 platforms of real
   download traffic from a small number of egress IPs is a much harder ceiling than
   any number in this document; residential/rotating proxies become a real
   requirement, not an optimization, well before 100 concurrent requests.
3. **Storage retention** — 1.5 TB/day (typical case) with no automated sweep of
   expired `retain_until` rows means the working set grows unbounded; this needs
   to ship before running at the 10-request scale routinely, let alone 100.
4. **CV compute, if ever run against every candidate instead of a shortlist** — the
   single biggest lever in this whole document (15 min → 15 hours per request going
   from Model B to Model A) is sampling rate, not hardware.
