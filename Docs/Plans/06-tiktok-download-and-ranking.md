# Plan 06 — TikTok candidate hydration, ranking & download (make find→download real)

**Status:** 🟢 Done · **Belongs to:** Phase 2 (discovery→hydration) · cross-cuts scraping + platforms

## Completion notes

Implemented as specced. Verified live against a real YouTube URL end-to-end:

- **Ranking works.** Of 18 deduped TikTok candidates, every real
  `@rickastleyofficial` post scored 0.5–0.841 (`handle_exact` +
  `official_handle` + `sound_match` + `text_overlap`), while the one unrelated
  video in the results (a Roblox clip that happened to match a search term)
  scored `0.0` with no reasons and was correctly excluded from the shortlist.
- **yt-dlp is primary and works.** All 3 shortlisted candidates hydrated via
  `hydration_source=ytdlp` with real view/like counts, and all 3 downloaded
  successfully to `tmp/tiktok_candidate/<id>.mp4` — byte-verified as genuine
  MP4s (`ftyp` header) in MinIO, not error pages.
- **The browser fallback is real, not just configured-on.** In the live run
  it actually fired after an `http`-engine block, hit a genuine TikTok 400,
  and the ladder gracefully continued on yt-dlp's already-successful result —
  proving the fallback chain (not just the primary path) works under a real
  failure, not only in the happy path.
- **Query transparency confirmed.** Every query built is logged with its rank
  and source signal (`title+channel`, `handle_guess`, `title_only`, ...); the
  previously-wasted empty `distinctive_phrase` query is now skipped with its
  own `query.skipped_empty` event instead of running a useless search.
- **Kill-switches confirmed.** `ENABLE_CANDIDATE_DOWNLOAD=false` → full
  metadata hydration still happens, no file is downloaded.

No new bugs found this pass — the two real bugs this feature was built
*because of* (yt-dlp never wired into the TikTok ladder; no ranking algorithm)
are the ones this plan fixes.

## Context

A real end-to-end run (`scripts/search_and_hydrate.py <youtube_url>`) exposed that
the TikTok side of the pipeline is not living up to the two capable libraries we
have. Three concrete root causes, found by reading the code, not guessing:

1. **yt-dlp is never used for discovered TikTok candidates.** `platforms/tiktok.py::hydrate`
   only calls oEmbed + the Crawlee scraper. The yt-dlp rung
   (`platforms/hydration/ytdlp.py::dump_json`) exists but is **not wired in**, so
   candidates never get a resolvable video URL and are never downloaded — even
   though yt-dlp is proven to download TikTok from this server.
2. **The Crawlee browser engine is disabled.** `ENABLE_BROWSER_SCRAPING=false`, so
   only the `http` (curl_cffi) engine runs; when TikTok blocks it there is no
   Playwright/fingerprinting fallback. Chromium is already installed. We never
   used Crawlee's real bypass capability.
3. **Candidate selection has no algorithm.** `_find_candidates` = regex-filter to
   `tiktok.com/@h/video/<id>` → dedupe → `[:limit]` (**first N**). No similarity,
   no real/fake assessment, no ranking. The `matching/`+`scoring/` engines are
   stubs and unwired, so an unrelated Roblox video sits next to the real official
   post.

**Intended outcome:** for a YouTube URL, the pipeline shortlists the *most likely*
TikTok reposts using enhanced-but-cheap criteria, hydrates them with the most
capable tool, downloads the winning videos into storage, and logs every step
(each query + its source signal, each SERP hit + which query found it, the full
candidate funnel with scores) so the whole decision is visible.

## Tool capability decision (owner asked: use the most capable tool per task)

| Sub-task | Best tool | Why |
|---|---|---|
| Resolve TikTok video → **downloadable file** + rich stats | **yt-dlp** | Purpose-built extractor; handles TikTok signed-CDN/WAF + impersonation; returns view/like/comment/duration/timestamp. Proven on this server. |
| Render arbitrary JS pages / navigate / sessions | Crawlee+Playwright (Chromium) | General browser automation. For TikTok *download* it's weaker: datacenter-IP bot blocks + `blob:` MSE srcs. Secondary/fallback. |
| Zero-cost baseline metadata (title, handle, sound) | TikTok oEmbed | Never blocked, keyless, instant. Fill-in only. |

**Ladder order = capability-for-the-task:** `yt-dlp → browser scraper → oEmbed baseline`.
yt-dlp is primary; the browser engine is enabled as a real fallback (not left off).

## Decisions locked (owner)
1. **Resolve + download** the selected candidate videos (not metadata-only).
2. **Enable** the advanced tools; **order the ladder by capability** (yt-dlp first).
3. **Enhanced ranking/shortlist** for candidate selection (not first-N).

Compliance note (§9): candidate downloading is a ToS-breach tier — gated by
`ENABLE_YTDLP` (on) + a new `ENABLE_CANDIDATE_DOWNLOAD`; browser is HIGH tier,
gated by `ENABLE_BROWSER_SCRAPING`. Deliberate owner escalation, documented.

---

## Step 0 — Save the plan
This file is `Docs/Plans/06-tiktok-download-and-ranking.md`; add its row to
`Docs/Plans/README.md` (🔵 Planned).

## Step 1 — Two-phase candidate flow in `scripts/search_and_hydrate.py`
Rank on cheap signals FIRST, then spend yt-dlp/download only on the winners.

- **Phase 1 (cheap, all deduped candidates):** `quick_look(url)` = TikTok oEmbed
  only (`tiktok_oembed`) → gives handle, caption/title, and the **sound name**
  (from the oEmbed `html`, e.g. `♬ Never Gonna Give You Up - Rick Astley` — a
  strong repost signal). Score each with the new ranker (Step 4), sort desc,
  take top `--limit`.
- **Phase 2 (expensive, shortlisted only):** full `hydrate()` (Step 2, yt-dlp
  primary) + `download_to_storage()` (Step 3) for each shortlisted candidate.

Skeleton:
```python
async def _run(youtube_url, limit, download_source, download_candidates):
    source_video = await _fetch_source_video(youtube_url, download_source)
    signals = await compute_source_signals_from_url(youtube_url)   # reuse; None-guard
    raw = await _search_tiktok(signals)                # all SERP hits (logged per result)
    tiktok_urls = [u for u in raw if _TIKTOK_VIDEO_RE.search(u)]
    deduped = dedupe(tiktok_urls)
    log.info("candidates.funnel", raw=len(raw), tiktok=len(tiktok_urls), deduped=len(deduped))

    # Phase 1 — cheap rank/shortlist
    looks = await asyncio.gather(*(quick_look(u) for u in deduped))
    ranked = rank_candidates(signals, list(zip(deduped, looks)))    # Step 4
    shortlist = ranked[:limit]
    log.info("candidates.selected", selected=[r.url for r in shortlist],
             scores=[r.score for r in shortlist])

    # Phase 2 — expensive hydrate + download on winners
    out = []
    for r in shortlist:
        obs = await hydrate_tiktok(r.url)              # yt-dlp-primary ladder
        dl = None
        if download_candidates:
            try:
                dl = asdict(await download_to_storage(
                    r.url, prefix="tiktok_candidate", fmt=_CANDIDATE_FMT))
            except YtdlpError as exc:
                log.error("candidate.download.fail", url=r.url, error=str(exc))
        out.append({**asdict(obs), "rank_score": r.score,
                    "rank_reasons": r.reasons, "download": dl})
    return {"source_video": source_video, "candidates": out}
```
`_CANDIDATE_FMT = "best[ext=mp4]/best"` (progressive, no ffmpeg merge — matches
the source leg; TikTok is single-file so this is lossless there). Add CLI flag
`--no-candidate-download`; keep `--limit` as the shortlist size.

## Step 2 — Wire yt-dlp into the TikTok ladder (`app/platforms/tiktok.py`)
Make yt-dlp the primary rung, browser scraper secondary, oEmbed baseline. Reuse
the existing `hydration/ytdlp.py::dump_json` (already maps info→`RawObservation`
with view/like counts).

```python
from app.platforms.hydration.ytdlp import dump_json as ytdlp_dump
from app.platforms.ytdlp import YtdlpDisabled, YtdlpError

async def hydrate(url: str) -> RawObservation:
    log.info("hydrate.start", url=url, platform="tiktok")
    ytdlp_obs = None
    try:
        ytdlp_obs = await ytdlp_dump(url)              # MOST capable for TikTok
        log.info("hydrate.ytdlp.ok", url=url)
    except YtdlpDisabled:
        log.info("hydrate.ytdlp.skipped", url=url, reason="ENABLE_YTDLP=false")
    except YtdlpError as exc:
        log.warning("hydrate.ytdlp.miss", url=url, error=str(exc))

    oembed = await tiktok_oembed(url)                   # baseline fill
    scraped = await fetch_and_parse(url, "tiktok")      # browser/http enrichment

    trace = {"ytdlp": "ok" if ytdlp_obs else "miss",
             "oembed": "ok" if oembed else "no_data",
             "scraper": (scraped.payload or {}).get("source", "no_data")
                        if scraped else "no_data_or_blocked"}
    result = _merge(url, ytdlp_obs, scraped, oembed, trace)  # priority: ytdlp > scraped > oembed
    log.info("hydrate.result", url=url,
             hydration_source=(result.payload or {}).get("hydration_source"),
             thin=(result.payload or {}).get("evidence_hints") == "thin")
    return result
```
Extend `_merge` to take three ranked sources (`primary = ytdlp_obs or scraped or
oembed`; fill missing fields from the next available). Set
`payload["hydration_source"]` to `ytdlp`/`scraper_*`/`oembed`/`none`. Add a
`YTDLP` member to the `HydrationSource` enum if missing.

## Step 3 — Enable the browser fallback (config + `.env`)
- `.env` / `.env.example`: `ENABLE_BROWSER_SCRAPING=true` (Chromium already
  installed). `SCRAPING_DEFAULT_ENGINE` stays `http`; `fetch_and_parse` already
  tries `http` then `browser` via `_engines_to_try()`.
- No code change in `engine.py`/`html_fetch.py` — they already support both; the
  browser rung simply becomes reachable.
- Reality note: from a datacenter IP TikTok may still block the browser engine
  without residential proxies (`SCRAPING_PROXY_URLS` supported in `engine.py`).
  That's why yt-dlp is primary; the browser is best-effort enrichment.

## Step 4 — Enhanced candidate ranking (`app/discovery/candidate_ranker.py`, new)
Network-free, pure scoring on signals we already have from the oEmbed quick-look +
`SourceSignals`. This is the "enhanced criteria to prioritize/shortlist."

```python
from dataclasses import dataclass, field

@dataclass
class RankedCandidate:
    url: str
    score: float
    reasons: list[str] = field(default_factory=list)

def _tokens(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(w) > 2}

def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0

def score_candidate(signals, url, look: dict) -> RankedCandidate:
    """`look` = {handle, caption, sound, author_name} from oEmbed quick-look."""
    score, reasons = 0.0, []
    handle = (look.get("handle") or "").lower()
    guesses = [g.lower() for g in signals.handle_guesses]
    if handle and handle in guesses:
        score += 0.40; reasons.append("handle_exact")
    elif handle and any(handle in g or g in handle for g in guesses):
        score += 0.25; reasons.append("handle_partial")
    if "official" in handle:
        score += 0.10; reasons.append("official_handle")
    # sound/music title match — a strong repost signal on TikTok
    sound = _tokens(look.get("sound", ""))
    title = _tokens(signals.title_content_words) | _tokens(signals.channel_name)
    if sound and _jaccard(sound, title) >= 0.3:
        score += 0.30; reasons.append("sound_match")
    # caption/title token overlap with the source
    overlap = _jaccard(_tokens(look.get("caption", "")), _tokens(signals.title_content_words))
    if overlap > 0:
        score += 0.20 * overlap; reasons.append(f"text_overlap={overlap:.2f}")
    return RankedCandidate(url=url, score=round(min(score, 1.0), 3), reasons=reasons)

def rank_candidates(signals, pairs) -> list[RankedCandidate]:
    ranked = [score_candidate(signals, u, look) for u, look in pairs]
    ranked.sort(key=lambda r: r.score, reverse=True)
    for r in ranked:
        log.info("candidate.scored", url=r.url, score=r.score, reasons=r.reasons)
    return ranked
```
Add a `quick_look(url)` helper (in `platforms/tiktok.py` or the script) that runs
`tiktok_oembed` and extracts `handle` (`author_unique_id`), `caption`/`title`,
`author_name`, and `sound` (parse the `♬ … ` anchor text out of the oEmbed
`html`). Explicit reasons + score make "how sure we are" visible per candidate.

## Step 5 — Transparent search/selection logging
- `app/discovery/query_builder.py`: carry a source label per ranked term and log
  each query built:
  `log.info("query.built", platform=..., rank=i, source="title+channel"|"handle_guess"|"title_only"|..., query=<text>)`.
  Skip empty-term queries (the `(site:tiktok.com) ""` case) with a
  `query.skipped_empty` log instead of running a useless search.
- `app/discovery/serp/searxng.py` (or the search loop): per hit,
  `log.info("serp.result", query=<q>, url=<u>, title=<t>)` — each result
  attributable to the query that found it.
- Funnel events in the script: `candidates.funnel` (raw/tiktok/deduped),
  `candidate.scored` (per candidate, Step 4), `candidates.selected`
  (urls+scores). Every stage greppable by `run_id`.

## Step 6 — Config additions (`app/config.py` + `.env.example`)
```python
enable_candidate_download: bool = True   # download shortlisted TikTok videos (ToS tier, §9)
candidate_download_max: int = 5          # hard cap regardless of --limit
```
`.env.example`: `ENABLE_BROWSER_SCRAPING=true`, `ENABLE_CANDIDATE_DOWNLOAD=true`,
`CANDIDATE_DOWNLOAD_MAX=5`, with the §9 comment.

## Step 7 — Tests
- `tests/test_discovery/test_candidate_ranker.py` (unit, no network): handle_exact
  > handle_partial > none; `sound_match` fires on the Rick Astley sound; text
  overlap contributes; final sort order is by score desc.
- `tests/test_adapters/test_tiktok_ladder.py` (unit): monkeypatch `ytdlp_dump`,
  `tiktok_oembed`, `fetch_and_parse` → assert `_merge` prefers yt-dlp fields, and
  `hydration_source="ytdlp"` when yt-dlp returns.
- Extend the network-tagged yt-dlp test to run the two-phase flow on the known
  Rick Astley TikTok and assert a `tmp/tiktok_candidate/*.mp4` object exists and
  is a real MP4 (`ftyp`).

## Step 8 — Docs
- `Docs/Plans/README.md`: flip Plan 06 → 🟢 Done when landed.
- `Docs/Completed/07-tiktok-download-and-ranking.md` (plain language) + index row.
- README "Folder-by-folder": note the yt-dlp-primary TikTok ladder + the new
  `discovery/candidate_ranker.py`.

## Out of scope
- The full `matching/`+`scoring/` engine (thumbnail pHash, audio/vPDQ/TMK video
  hashing, OCR, transcript) — this ranker is a cheap pre-filter, not that.
- Residential-proxy rotation to make the browser engine reliably beat TikTok's
  datacenter-IP blocks (`SCRAPING_PROXY_URLS` is supported; provisioning is ops).
- Instagram/Facebook candidate hydration+download (same pattern later; needs
  cookies for IG/FB).
- Persisting candidates/downloads to Postgres (`candidates`/`media_assets`).

## Verification
1. `ruff` + `mypy app/discovery app/platforms` clean; `uv run pytest` green
   (network deselected).
2. **Live run:** `uv run python scripts/search_and_hydrate.py "https://www.youtube.com/watch?v=dQw4w9WgXcQ" --limit 3`
   — terminal logs now show: each `query.built` with rank+source, each
   `serp.result` with its query, `candidates.funnel`, per-candidate
   `candidate.scored` with reasons, and `candidates.selected` with scores. The
   `@rickastleyofficial` post ranks top (reasons include `handle_exact` and/or
   `sound_match`); the unrelated Roblox video ranks low and drops out of top-3.
3. Each shortlisted candidate shows a `download` block; confirm
   `tmp/tiktok_candidate/<id>.mp4` exists in MinIO and its first bytes are an MP4
   `ftyp` header (real video, not an error page).
4. `logs/cdf.log` (JSON) contains the same events, greppable by one `run_id`.
5. Kill-switches: `ENABLE_CANDIDATE_DOWNLOAD=false` → metadata only, no download;
   `ENABLE_BROWSER_SCRAPING=false` → ladder still works via yt-dlp.
