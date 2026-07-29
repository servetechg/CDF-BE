# 07 — TikTok candidate hydration, ranking & download

**Completed:** 2026-07-24 · **Related plan:** [Docs/Plans/06-tiktok-download-and-ranking.md](../Plans/06-tiktok-download-and-ranking.md)

## What this is

When the system finds TikTok videos that might be reposts of a YouTube video,
it now (1) actually judges how likely each one is to be a real match instead
of just picking the first few results, and (2) downloads the real video file
for the ones it's confident about — closing the gap where TikTok candidates
were found but never really evaluated or downloaded.

## Why it was built

A real test run exposed three problems: TikTok candidates were selected by
taking whichever few results came back first, with no assessment of whether
they were actually relevant — an unrelated video could and did end up
sitting next to the real official post. On top of that, the system's best
download tool (the one already proven to fetch real TikTok videos) was never
actually used on these candidates, and a second, more powerful scraping
capability sat switched off entirely. This closes all three gaps.

## How it works

For every YouTube link, the system now works in two stages:

1. **Cheap first look, at scale.** Every TikTok candidate found gets a quick,
   free check — its creator handle, its caption, and (cleverly) the *song
   name* TikTok attaches to it, since reposts of a music video usually keep
   or reference the original track. Each candidate is scored on how well
   these line up with the source video, and each score comes with plain-English
   reasons (e.g. "handle matches exactly," "song matches," "text overlaps").
2. **Full effort, only on the winners.** Only the highest-scoring handful move
   on to the expensive step: pulling complete details and downloading the
   actual video file, using the most capable tool for the job first (the
   proven video-download library), with a backup scraping tool available if
   needed.

This means the system spends its real effort only on the candidates worth
spending it on, and every decision — every search made, every candidate
considered, every score given — is written to the logs so nothing is a black
box.

## What's included

- A real scoring system for TikTok candidates: creator-handle matching, official-account detection, song/music matching, and caption text overlap — each with visible, plain-English reasons.
- The system's best download tool now runs on every shortlisted TikTok candidate, not just the original YouTube video.
- A backup, more advanced scraping tool is now switched on as a second attempt when the first approach is blocked.
- Full transparency logging: every search term used and why, every search result, the complete narrowing-down funnel (how many results → how many were real TikTok links → how many after removing duplicates → which ones were chosen and why).
- A wasted, empty search that was silently running before is now skipped and logged as skipped.
- Separate on/off switches so candidate downloading specifically (as opposed to just reading details) can be turned off without affecting anything else.

## What's NOT included yet

- This is a fast, cheap pre-check — not the full, much deeper video-comparison system (matching frame-by-frame, audio fingerprints, etc.) that would give a definitive yes/no answer. That remains a separate, bigger piece of future work.
- The backup scraping tool can still get blocked by TikTok when running from this server's internet address; making it reliably succeed would need a pool of "residential" internet addresses, which is a separate, ongoing operational task, not a code fix.
- Instagram and Facebook candidates aren't scored or downloaded this way yet — same idea, planned for later once those platforms are wired up.
- Nothing is saved to the permanent database yet; this still runs as a standalone, on-request check.

## Where to look in the code

- `app/discovery/candidate_ranker.py` — the scoring logic and its plain-English reasons.
- `app/platforms/tiktok.py` — the updated decision order (best tool first, backups after) and the quick free first-look check.
- `scripts/search_and_hydrate.py` — the two-stage flow: cheap check on everyone, full effort on the winners.

## How it was verified

- Ran the full process on a real YouTube video and watched it search TikTok,
  score 18 real candidates, and correctly rank every genuine official post
  above the one unrelated video that had shown up in search results (which
  scored zero and was dropped).
- Confirmed the three highest-scoring candidates were downloaded for real —
  three actual video files, byte-verified as genuine videos, saved to storage.
- Watched the backup scraping tool genuinely kick in for real when the first
  approach got blocked, confirming it's a real safety net and not just
  switched on without effect.
- Confirmed the on/off switch for downloading works: turned it off and
  confirmed full details still came through with no file downloaded.
- All automated checks (tests, code style, type-safety) pass clean.
