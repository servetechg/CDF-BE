# 09 — Gemini-generated search queries + enhanced matching

**Completed:** 2026-07-28 · **Related plan:** [Docs/Plans/08-gemini-queries-and-matching.md](../Plans/08-gemini-queries-and-matching.md)

## What this is

Two fixes to the two weakest parts of the pipeline: the search queries used
to find TikTok candidates were nearly useless, and the scoring that decides
"is this really the same video?" was ignoring information it already had.
Both are fixed now, and search queries can optionally be improved further
using a free Google AI (Gemini) key — but the system works completely fine
without one.

## Why it was built

Real runs showed both problems directly, not by assumption:

- **Searches were degenerating to one giant word-for-word phrase search.**
  The code that decides what to search for only ever looked at a video's
  title and channel name — it never looked at the description or tags, even
  though that data was already sitting there. Two of the six search
  strategies the system was designed to use were permanently empty because
  of this, so most runs boiled down to "search for the exact title" (which
  almost never matches a repost's caption) plus "search for the channel
  name" (too broad to be useful).

- **Matching was throwing away a strong signal it already had.** When
  checking a TikTok candidate, the system fetches the name of the song/sound
  attached to that clip — but that information was only ever used to help
  rank candidates for downloading, then discarded before the real scoring
  ever saw it. Meanwhile, two other signals (description overlap, hashtag
  overlap) were being computed and stored but literally multiplied by zero
  in the final score — all that work, never counted.

## How it works

**Search queries, two layers:**
1. The system now builds its queries from the video's full details — title,
   description, and tags — not just the title and channel name. This alone
   fixed the "two empty slots" problem and turned 2 real search attempts
   into 6.
2. Optionally, if a free Gemini API key is configured, the system asks
   Gemini to suggest a handful of natural search phrases based on that same
   video information, and searches those too. If Gemini is off, has no key,
   times out, hits its free quota, or returns something unusable — the
   system silently falls back to step 1's rule-based queries. Gemini is
   never required for the pipeline to work; it's a bonus when it's there.
   Results are cached per video, so re-checking the same video never costs
   Gemini quota twice.

**Matching, three additions:**
1. All text comparisons now clean the text first — stripping emoji,
   hashtags, @mentions, links, and boilerplate phrases like "(Official
   Video)" or "4K Remaster" — so two captions that mean the same thing but
   are formatted differently score properly close instead of falsely far
   apart.
2. The song/sound name attached to a TikTok clip is now compared against the
   source video's title and channel and counted toward the final score —
   catching reposts where someone rewrote the caption but kept the original
   audio.
3. A new "shared names and numbers" signal compares proper nouns and
   distinctive numbers (player names, team names, scorelines, years) between
   the source and the candidate — useful exactly for sports/news clips where
   the wording differs but the specific facts don't.

The scoring formula itself was retuned to make room for these (a new
version, `v3.0` — the old `v2.0` formula is kept untouched forever, so any
video scored under it in the past still means exactly what it always meant).

## What's included

- Search queries built from the video's full metadata (title + description +
  tags), not title-only.
- Optional Gemini-generated search queries, fully opt-in via one env var and
  one API key, with automatic silent fallback on any failure.
- Query results cached per video so repeat analysis is free of Gemini quota.
- Text cleanup (emoji/hashtag/mention/boilerplate stripping) shared across
  every text-based comparison.
- A new "sound/music match" signal using the TikTok clip's audio track name.
- A new "shared names and numbers" signal using proper nouns and scorelines.
- Description overlap and hashtag overlap now actually count toward the
  score (previously computed but weighted at zero).
- A new `v3.0` scoring formula version; `v2.0` is frozen and untouched.
- A guardrail so a single shared name (e.g. just "Portugal") can't alone
  push a match all the way to "repost" — it takes real corroboration.

## What's NOT included yet

- Gemini is used **only** to suggest search phrases — it never makes the
  match/no-match decision. That decision stays fully rule-based and
  reproducible, by deliberate design choice.
- Deep audio/video fingerprinting (the strongest possible signals) are still
  a future phase — see [Plan 07](../Plans/07-db-persistence-and-scoring.md)'s
  "out of scope" section; nothing about this work changes that timeline.

## Where to look in the code

- `app/discovery/source_signals.py` — builds the search/compare signal set
  from the video's full details, not just its title.
- `app/infra/gemini.py` — the one place that talks to Gemini; never raises,
  always falls back to `None` on any failure.
- `app/discovery/llm_queries.py` — turns Gemini's suggestions into real,
  `site:`-scoped search queries (the scoping is always applied by our code,
  never left to the model).
- `app/matching/textnorm.py` — the shared text cleanup used before any text
  comparison.
- `app/matching/sound.py` — the sound/music-name comparison.
- `app/matching/entities.py` — the shared names/numbers comparison.
- `app/scoring/weights.py` — the `v3.0` scoring formula (`v2.0` untouched).
- `app/scoring/confidence.py` — reads its weights from `weights.py` directly,
  so the two files can no longer silently disagree with each other.

## How it was verified

- Ran the pipeline against a real video with an intentionally invalid Gemini
  key (a genuine 403 from Google) and confirmed the run still completed
  normally end-to-end — Gemini failing did not stop or degrade the run.
- Compared real database output before/after: search queries went from 2
  meaningful attempts to 6 per run, adding real new hits (10 results each)
  that the old title-only approach never found.
- Compared real match-signal output before/after: the sound-match signal
  came out as the *strongest* signal on average (0.61) across real
  candidates, and overall text-similarity scores rose from ~0.09 average to
  ~0.58 average on the same real video.
- Confirmed a real official account is now correctly labeled "official"
  instead of a vague "possible," on real data.
- Ran the full automated test suite (191 tests) plus linting and type
  checking — all clean.
- Found and fixed a real bug during this verification: an error message from
  a failed Gemini call was including the API key inside the logged text.
  Fixed immediately, confirmed the key no longer appears anywhere in the log
  files, and added a permanent test so this can't silently come back.
