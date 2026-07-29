# Plan 08 — Gemini-generated search queries + enhanced matching

**Status:** 🔵 Planned · **Belongs to:** Phase 2 (discovery) + Phase 3 (scoring)

## Context

Two related quality problems, both confirmed against real data in the live DB
(not hypothesised):

### Problem 1 — the search queries are close to useless

`compute_source_signals_from_url()` builds `SourceSignals` from **oEmbed
only** (title + channel name). Meanwhile `run_analysis` already holds the
full yt-dlp `info` dict — description, tags, duration, uploader — and throws
all of it away for signal-building. Consequence: `distinctive_phrase`,
`noun_chunks`, and `rare_hashtags` are **declared on the dataclass but never
populated**, so 2 of the 6 query slots always skip and the rest degenerate to
naive rules.

Real output for a real source video ("Cristiano Ronaldo Goal | Portugal 2-1
Croatia | FIFA World Cup 2026™", 558-char description):

```
rank 1  title+channel  (site:tiktok.com) "Cristiano Ronaldo Goal Portugal 2-1 Croatia FIFA World Cup 2026" FIFA
rank 3  handle_guess   (site:tiktok.com) fifa
```

Rank 1 is an **exact-phrase** search of the entire title — essentially no
TikTok caption will ever contain that string. Rank 2 was skipped (empty
`distinctive_phrase`). Rank 3 is a bare channel handle — uselessly broad,
returns arbitrary FIFA content. A human searching TikTok for this clip would
type `ronaldo portugal croatia goal` or `ronaldo world cup 2026 goal` —
short, natural, entity-led. That is exactly the gap an LLM closes.

### Problem 2 — the similarity matching is noisy

- `title_cos` compares a **YouTube title** against a **TikTok caption** — two
  structurally different kinds of text. Real measured value on a genuine
  match: `0.085`.
- **No text normalization**: emoji, inline `#hashtags`, `@mentions`, URLs, and
  boilerplate (`(Official Video)`, `4K Remaster`, `| Lyrics`, `HD`) all
  pollute both sides of every comparison.
- The **TikTok sound/music name** — the single strongest cheap signal for
  repost detection, already fetched in `candidate_ranker.quick_look()` — is
  used in the *pre-filter* and then **thrown away**. It is never persisted as
  a `match_signals` row and never contributes to `confidence`.
- `description_cos` and `hashtag_jaccard` are computed and stored but carry
  **zero weight** in `v2.0` — they cannot move the score at all.
- No entity/keyword overlap. For the Ronaldo clip, matching the tokens
  `ronaldo` / `portugal` / `croatia` is far more meaningful than a
  whole-string cosine, but nothing computes it.
- `WEIGHTS_V2_0` still allocates **70%** of total weight to media signals
  (`audio_fp` .30 + `tmk` .25 + `videohash` .15) that **never run today**.
  Renormalization handles their absence correctly, but it means the live
  score rides entirely on 5 weak, un-normalized signals.

**Intended outcome:** queries a human would actually type (LLM-generated from
the *full* metadata, with the rule-based builder as a hard fallback), and a
matching stack that compares normalized text, scores the sound signal it
already has, and gives real weight to the signals that actually exist today.

## Decisions locked (owner)
1. **Gemini model: `gemini-2.5-flash-lite`** — highest free-tier limits,
   ample for a ~1-call-per-run job. Model name is env-configurable.
2. **Matching stays deterministic** — no LLM call in the scoring path. All
   improvements are code-only: normalization, the sound signal, entity
   overlap, and re-weighting. Keeps scoring fast, free, reproducible, and
   offline-testable.

## Non-negotiable constraints
- **Gemini is never load-bearing.** Missing key, HTTP error, timeout, quota
  exhaustion, or malformed JSON → log it and **fall back to the existing
  rule-based `build_query_battery`**. A Gemini outage must never fail a run.
- **`site:` scoping is ours, not the LLM's.** The model returns bare search
  *terms*; we wrap them with the platform `site:` clause deterministically.
  Never trust the model to construct the dork.
- **Never mutate `v2.0` weights.** Retuning writes a **new** `SCORE_VERSION`
  (`v3.0`), per §7.5 — a lead scored six months ago must still reproduce.
- **Secrets stay in `.env`.** The API key is read via `app/config.py` only;
  it is never logged, never committed, and `.env.example` gets a blank
  placeholder.

---

## Step 0 — Save the plan
This file is `Docs/Plans/08-gemini-queries-and-matching.md`; add its row to
`Docs/Plans/README.md` (🔵 Planned).

## Step 1 — Config + secret (`app/config.py`, `.env`, `.env.example`)

```python
    # --- Gemini (LLM query generation) — Docs/Plans/08 --------------------
    # Free-tier Google AI Studio key. Query generation only — never in the
    # scoring path (owner decision: matching stays deterministic).
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash-lite"
    gemini_timeout_seconds: float = 20.0
    # Kill-switch. Off OR a missing key => rule-based query builder is used.
    enable_llm_queries: bool = True
    llm_queries_per_platform: int = 5
    # Cache generated queries per source video so a re-run of the same video
    # costs zero Gemini quota.
    llm_query_cache_ttl_seconds: int = 86_400
```

`.env` (real key — the owner already generated one) and `.env.example`
(blank placeholder + comment):
```
GEMINI_API_KEY=
GEMINI_MODEL=gemini-2.5-flash-lite
ENABLE_LLM_QUERIES=true
LLM_QUERIES_PER_PLATFORM=5
```

Confirm `.env` is gitignored before writing the real key into it.

## Step 2 — Feed the FULL source metadata into `SourceSignals`

**This is the highest-leverage fix in the plan and it benefits the fallback
path too** — even with Gemini disabled, queries get dramatically better.

In `app/discovery/source_signals.py`, add a builder that takes the yt-dlp
`info` dict the orchestrator already has, and actually populates the fields
that exist:

```python
_BOILERPLATE_RE = re.compile(
    r"\b(official\s+(music\s+)?video|official\s+audio|lyrics?|lyric\s+video"
    r"|4k|hd|remaster(ed)?|full\s+video|music\s+video|mv)\b",
    re.IGNORECASE,
)

def _distinctive_phrase(description: str | None) -> str:
    """The longest quoted or capitalised multi-word phrase in the first
    paragraph — the bit most likely to be echoed verbatim in a repost."""
    ...

def _noun_chunks(title_clean: str, description: str | None) -> list[str]:
    """Capitalised runs + numeric tokens (scorelines, years, edition names)
    — cheap proper-noun extraction, no NLP model needed."""
    ...

def build_source_signals(info: dict[str, Any]) -> SourceSignals:
    """Build from the FULL yt-dlp info dict (title, description, tags,
    duration, upload date) instead of oEmbed's title+channel. Populates
    distinctive_phrase / noun_chunks / rare_hashtags, which
    `compute_source_signals_from_url` leaves permanently empty."""
    title_clean = _clean_title(info.get("title") or "")
    channel = info.get("uploader") or ""
    tags = [t.lower() for t in (info.get("tags") or [])]
    return SourceSignals(
        title_clean=title_clean,
        title_content_words=_content_words(title_clean),
        noun_chunks=_noun_chunks(title_clean, info.get("description")),
        channel_name=channel,
        handle_guesses=handle_guesses(channel),
        distinctive_phrase=_distinctive_phrase(info.get("description")),
        rare_hashtags=_rare_hashtags(tags, info.get("description")),
        duration_seconds=info.get("duration"),
        published_at=...,
    )
```

Keep `compute_source_signals_from_url` (the oEmbed path) as the fallback for
callers with no `info` dict — but `run_analysis` must switch to
`build_source_signals(info)`.

Log `signals.built` with counts for each newly-populated field so the fix is
visibly working in the terminal.

## Step 3 — The Gemini client (`app/infra/gemini.py`, new)

The **only** module that talks to Gemini. Plain `httpx` against the REST API —
no new SDK dependency; reuses the shared client and retry posture in
`app/infra/http.py`.

```python
"""The single wrapper around the Gemini API. See Docs/Plans/08.

REST via httpx rather than the google-genai SDK: we already depend on httpx
+ tenacity, the request is one POST with a JSON schema, and keeping the
surface this small means a Gemini outage is trivially contained. Never
raises — every failure path returns None so callers fall back.
"""

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


async def generate_json(
    prompt: str, response_schema: dict[str, Any], *, temperature: float = 0.4
) -> dict[str, Any] | None:
    """Structured-output call. Returns the parsed JSON object, or None on
    ANY failure (no key, disabled, HTTP error, timeout, quota, bad JSON) —
    callers MUST treat None as 'use the fallback', never as an error."""
    if not settings.gemini_api_key:
        log.info("llm.skipped", reason="no GEMINI_API_KEY configured")
        return None

    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": response_schema,
            "temperature": temperature,
            "maxOutputTokens": 1024,
        },
    }
    url = GEMINI_URL.format(model=settings.gemini_model)
    log.info("llm.request.start", model=settings.gemini_model)
    try:
        resp = await get_client().post(
            url, json=body, params={"key": settings.gemini_api_key},
            timeout=settings.gemini_timeout_seconds,
        )
        if resp.status_code == 429:
            log.warning("llm.request.rate_limited", model=settings.gemini_model)
            return None
        resp.raise_for_status()
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
    except Exception as exc:   # noqa: BLE001 — every failure is a soft miss
        log.warning("llm.request.fail", error=str(exc)[:300])
        return None
    log.info("llm.request.ok", model=settings.gemini_model)
    return parsed
```

**Never log `settings.gemini_api_key`.** It goes in `params`, and the
existing `_scrub_pii` processor in `app/infra/logging.py` should gain
`api_key`/`key` coverage if not already present.

## Step 4 — LLM query generation (`app/discovery/llm_queries.py`, new)

Produces the **same `BuiltQuery` shape** the rule-based builder returns, so
`orchestrator._search_tiktok` is indifferent to which path produced them.

```python
_SCHEMA = {
    "type": "object",
    "properties": {
        "queries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "rationale": {"type": "string"},
                },
                "required": ["query", "rationale"],
            },
        }
    },
    "required": ["queries"],
}

_PROMPT = """You are helping find re-uploads of a YouTube video on {platform}.

Source video
  Title:       {title}
  Channel:     {channel}
  Description: {description}
  Tags:        {tags}
  Duration:    {duration}s

Write {n} DISTINCT search queries a real person would type into a search
engine to find {platform} posts of THIS video.

Rules:
- Short and natural: 3-8 words. NOT the full title.
- Lead with the specific entities (people, teams, places, song names,
  scorelines, event names) — those are what a re-uploader writes.
- Vary the angle across queries: exact-ish phrase, entity combination,
  creator/handle style, colloquial phrasing, hashtag-style keywords.
- Do NOT include "site:", quotes, or any search-engine operators.
- Do NOT include generic filler words like "video", "watch", "full".
Return JSON only."""


async def generate_queries(
    signals: SourceSignals, info: dict[str, Any], platform: str
) -> list[BuiltQuery] | None:
    """Returns BuiltQuery list (site:-wrapped by us, NOT the model), or None
    to signal 'fall back to the rule-based battery'."""
    if not settings.enable_llm_queries:
        return None
    cached = await cache.get_json(_cache_key(info, platform))
    if cached:
        log.info("llm.queries.cache_hit", platform=platform)
        return [BuiltQuery(**q) for q in cached["queries"]]

    data = await generate_json(_PROMPT.format(...), _SCHEMA)
    if not data or not data.get("queries"):
        log.warning("llm.queries.fallback", platform=platform, reason="no usable response")
        return None

    domain_clause = " OR ".join(f"site:{d}" for d in PLATFORM_DOMAINS[platform])
    out: list[BuiltQuery] = []
    for i, item in enumerate(data["queries"][: settings.llm_queries_per_platform], start=1):
        term = _sanitize(item.get("query", ""))   # strip site:/quotes/operators the model may add anyway
        if not term:
            continue
        out.append(BuiltQuery(text=f"({domain_clause}) {term}", rank=i, source="llm"))
        log.info("llm.query.built", platform=platform, rank=i,
                 query=term, rationale=item.get("rationale", "")[:200])
    if not out:
        log.warning("llm.queries.fallback", platform=platform, reason="all queries empty after sanitize")
        return None
    await cache.set_json(_cache_key(info, platform), {"queries": [asdict(q) for q in out]},
                         ttl_seconds=settings.llm_query_cache_ttl_seconds)
    return out
```

`_sanitize()` must strip `site:`, quotes, `OR`/`AND` operators, and leading
`#` — defensive, because the model will occasionally ignore the instruction.

`query_source` becomes `"llm"` in the `searches` table, so a SQL query can
compare LLM-vs-rule-built performance directly (see Verification).

## Step 5 — Wire it into the orchestrator (`app/pipeline/orchestrator.py`)

One selection point, fallback fully explicit:

```python
async def _queries_for(signals: SourceSignals, info: dict, platform: str) -> list[BuiltQuery]:
    llm = await generate_queries(signals, info, platform)
    if llm:
        log.info("queries.source", platform=platform, source="llm", n=len(llm))
        return llm
    battery = build_query_battery(signals)
    rule = battery.get(platform, [])
    log.info("queries.source", platform=platform, source="rule_based", n=len(rule))
    return rule
```

`_search_tiktok` calls `_queries_for(...)` instead of `build_query_battery`
directly. Everything downstream (per-query `searches` rows, `search_results`
with `canonical_url`) is unchanged — Plan 07's tracking already records which
query found what, so the LLM-vs-rules comparison is free.

Also switch `run_analysis` to `build_source_signals(info)` (Step 2).

## Step 6 — Implement the Redis cache (`app/infra/cache.py`)

Currently both functions `raise NotImplementedError`. Needed so a re-run of
the same source video costs zero Gemini quota.

```python
async def get_json(key: str) -> dict | None:
    r = await _redis()
    raw = await r.get(key)
    return json.loads(raw) if raw else None

async def set_json(key: str, value: dict, ttl_seconds: int = ...) -> None:
    r = await _redis()
    await r.set(key, json.dumps(value), ex=ttl_seconds)
```
Use `redis.asyncio` (already a dependency) with a module-level lazy client,
mirroring `infra/http.py`'s pattern. Cache misses/failures must be
non-fatal — a dead Redis degrades to "call Gemini again", never an error.

## Step 7 — Text normalization (`app/matching/textnorm.py`, new)

The shared cleaner both sides of every text comparison go through.

```python
def normalize_for_match(text: str | None) -> str:
    """Strip the noise that makes YouTube-title vs TikTok-caption cosine
    meaningless: emoji, #hashtags, @mentions, URLs, and platform
    boilerplate ('official video', '4k remaster', 'lyrics', ...).
    Returns lowercase, whitespace-collapsed text."""

def extract_hashtags(text: str | None) -> set[str]:      # moved from orchestrator._hashtags
def extract_entities(text: str | None) -> set[str]:
    """Capitalised runs + numeric/scoreline tokens ('Ronaldo', 'Portugal',
    '2-1', '2026') — cheap proper-noun extraction, no NLP model."""
```

## Step 8 — New + fixed matching signals

**`app/matching/entities.py` (new)** — `entity_overlap(source_text, cand_text) -> float | None`,
IDF-free weighted Jaccard over `extract_entities()` output.

**`app/matching/sound.py` (new)** — `sound_match(sound_name, source_title, source_channel) -> float | None`.
Max of (normalized token Jaccard, MiniLM cosine) between the TikTok sound
name and the source title/channel. **This is the signal already computed in
`quick_look()` and currently discarded.**

**`app/matching/registry.py`** — add to `Evidence`:
```python
    sound_match: float | None = None
    entity_overlap: float | None = None
```
and to `_FIELD_TO_KIND`. Add `SOUND_MATCH = "sound_match"` and
`ENTITY_OVERLAP = "entity_overlap"` to `enums.EvidenceKind`.

**`app/pipeline/orchestrator.py::build_evidence`** —
- run `normalize_for_match()` on every text before `_cosine()`
- `title_cosine` = **best of** (title↔caption, title↔sound, content_words↔caption)
  rather than a single brittle pairing
- populate `sound_match` (needs `quick_look`'s sound name threaded through —
  simplest: have `platforms/tiktok.py::hydrate` put `sound` into
  `RawObservation.payload`, so it also lands in `hydrated_metadata` and is
  available to the network-free re-score path)
- populate `entity_overlap`
- extend `_evidence_row()` with the two new kinds

## Step 9 — Weight version `v3.0` (`app/scoring/weights.py`, `confidence.py`)

`v2.0` is **left untouched**. Add:

```python
WEIGHTS_V3_0: dict[str, float] = {
    # heavy media signals — unchanged, still dominate once they exist
    "audio_fp": 0.30, "tmk_pdqf": 0.25, "videohash": 0.15,
    # cheap signals — retuned, since these carry every decision today
    "sound_match": 0.12,       # NEW — strongest cheap repost signal
    "entity_overlap": 0.10,    # NEW
    "thumb_phash": 0.10,
    "title_cos": 0.08,
    "description_cos": 0.05,   # was computed but weighted 0
    "handle_jw": 0.05,
    "hashtag_jaccard": 0.04,   # was computed but weighted 0
    "duration": 0.03,
    "recency": 0.02,
}
WEIGHT_PRESETS["v3.0"] = WEIGHTS_V3_0
```

`confidence.py`: bump `SCORE_VERSION = "v3.0"`, add the four new/re-weighted
factor branches, and **drive the weights from `WEIGHT_PRESETS[SCORE_VERSION]`
instead of the current hard-coded literals** — today `weights.py` and
`confidence.py` duplicate the numbers and can silently drift.

`classify.py` guardrail update: the "lone thumbnail match" cap already
exists; add the same treatment for a lone `entity_overlap` (a single shared
proper noun is not a match).

## Step 10 — Tests

- `tests/test_matching/test_textnorm.py` — emoji/hashtag/mention/URL/boilerplate
  stripping; `"Rick Astley - Never Gonna Give You Up (Official Video) (4K Remaster)"`
  → `"rick astley never gonna give you up"`.
- `tests/test_matching/test_entities.py` — `Portugal 2-1 Croatia` vs a caption
  mentioning both teams scores high; unrelated text scores 0.
- `tests/test_matching/test_sound.py` — exact sound-name match ≈ 1.0;
  `"original sound - someone"` vs a real title ≈ 0.
- `tests/test_discovery/test_llm_queries.py` (**respx-mocked, no real API**) —
  happy path returns `BuiltQuery` list with `source="llm"` and `site:` wrapping;
  **and one test per fallback path**: no key → `None`, HTTP 500 → `None`,
  HTTP 429 → `None`, malformed JSON → `None`, model returns `site:`/quotes →
  sanitized away.
- `tests/test_discovery/test_source_signals.py` — `build_source_signals()`
  actually populates `distinctive_phrase` / `noun_chunks` / `rare_hashtags`
  (the fields that are permanently empty today).
- `tests/test_renormalization.py` must still pass unchanged — it is the
  guard on "missing signals are dropped, never zeroed".
- Update `tests/test_confidence.py` for `v3.0` values.

## Step 11 — Docs
- Flip Plan 08 → 🟢 Done in `Docs/Plans/README.md`.
- `Docs/Completed/09-gemini-queries-and-matching.md` (plain language) + index row.
- `DATABASE.md`: `searches.query_source` gains the `llm` value; `match_signals.signal`
  gains `sound_match` + `entity_overlap`; note `score_version` is now `v3.0`.
- `README.md`: new `infra/gemini.py`, `discovery/llm_queries.py`,
  `matching/textnorm.py|entities.py|sound.py` rows; document `GEMINI_API_KEY`.
- `Docs/Context/02-backend.md` §6/§7: the new signals + the `v3.0` preset.

## Out of scope (deliberately)
- **Any LLM call in the scoring path** — owner decision; matching stays
  deterministic, reproducible, and free.
- Instagram/Facebook query generation — the code is written platform-generic
  (`PLATFORM_DOMAINS`), but only TikTok is wired into the pipeline today.
- Deep media signals (`audio_fp`, `videohash`, `vpdq`, `tmk`, OCR,
  transcript) — still need ffmpeg/fpcalc; their `v3.0` weights are reserved
  so they dominate the moment they land.
- Paid Gemini tiers, key rotation, multi-key pooling.

## Verification
1. `ruff check app tests scripts` + `mypy app` clean; `uv run pytest` green
   (Gemini tests are respx-mocked, so the default suite still needs no network).
2. **Fallback works with Gemini OFF** — `ENABLE_LLM_QUERIES=false`, run the
   pipeline, confirm `queries.source source=rule_based` in the logs and that
   the run still completes. Repeat with a deliberately invalid
   `GEMINI_API_KEY` and confirm `llm.request.fail` → `llm.queries.fallback` →
   run still succeeds. **This is the most important check in the plan.**
3. **Query quality, side by side** — run the same Ronaldo-style source video
   before/after. Expect short entity-led queries
   (`ronaldo portugal croatia goal`) instead of the full-title exact phrase.
   Inspect them straight from the DB:
   ```sql
   select query_source, query_rank, query, result_count
   from searches where analysis_run_id = '<run>' order by query_rank;
   ```
4. **Query yield improved** — using Plan 07's tracking, compare candidates
   produced per query:
   ```sql
   select s.query_source, count(distinct sr.canonical_url) as raw_hits,
          count(distinct cv.id) as became_candidates
   from searches s
   left join search_results sr on sr.search_id = s.id
   left join candidate_videos cv
     on cv.video_url = sr.canonical_url and cv.analysis_run_id = s.analysis_run_id
   group by s.query_source;
   ```
   `llm` rows should show a materially better `became_candidates` ratio than
   the historical `title+channel` / `handle_guess` rows.
5. **Matching improved** — confirm `sound_match` and `entity_overlap` now
   appear in `match_signals`, and that a genuine repost's `confidence` rises
   relative to an unrelated video's:
   ```sql
   select cv.video_url, cv.classification, cv.confidence, cv.score_version,
          ms.signal, ms.strength
   from candidate_videos cv join match_signals ms on ms.candidate_video_id = cv.id
   where cv.analysis_run_id = '<run>' order by cv.confidence desc, ms.strength desc;
   ```
   Sanity-check honestly: a *different* video by the same creator should
   still score low — only the handle matches. That is correct behaviour, not
   a regression.
6. **Quota safety** — run the same source URL twice; the second run must log
   `llm.queries.cache_hit` and issue **no** Gemini request.
7. Confirm the key never appears in `logs/cdf.log`:
   `grep -i "AIza\|gemini_api_key" logs/cdf.log` returns nothing.
