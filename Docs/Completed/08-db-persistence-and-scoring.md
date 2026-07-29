# 08 — Database persistence & scoring (the foundational data pipeline)

**Completed:** 2026-07-25 · **Related plan:** [Docs/Plans/07-db-persistence-and-scoring.md](../Plans/07-db-persistence-and-scoring.md)

## What this is

Every run of the system now leaves a permanent, organized, trackable record
in the database — the source video, every candidate found, every video file
downloaded (with exactly where it's stored and a fingerprint of its
contents), every individual comparison made, and a final confidence score
ranking. Before this, running the pipeline just printed results to the
screen and then threw all of that work away.

## Why it was built

The system could already find TikTok videos, download them, and do a rough
first-pass ranking — but nothing was saved anywhere. Every run started from
zero, there was no way to look back at what was found before, and there was
no real judgment of "is this actually the same video" — just a cheap
pre-filter. This milestone gives the system permanent memory and turns that
cheap pre-filter into a real, evidence-based decision, while switching the
order of operations: download everything found first, so later, deeper
analysis always has the actual video file to work with.

## How it works

Every time the system analyzes a YouTube link, it now:

1. **Records the source video** — its title, description, stats, thumbnail — reusing the same record if that video is analyzed again later.
2. **Creates one tracking record for the whole run** ("job"), which everything else in that run is linked back to — so the complete story of any run can always be pulled back up later.
3. **Downloads every video candidate it finds** (up to a safe limit, adjustable in settings) — not just the ones that looked promising at a glance — because deeper analysis coming in a future upgrade needs the actual file, not just a link.
4. **Fingerprints every downloaded file** with a content hash, so identical videos are recognized as identical even if found through different links.
5. **Compares each candidate against the source** on several fronts — does the title match, does the description match, do the hashtags overlap, does the creator's account name match, does the length/timing line up, does the thumbnail look similar — and records EVERY one of these individual comparisons separately, not just a final number.
6. **Combines those comparisons into one overall confidence score**, weighted so the strongest signals count the most, and honestly drops any comparison it couldn't make instead of guessing.
7. **Makes a final call**: is this the official channel, a likely repost, an unlikely repost, unrelated, or "we don't have enough information to say" — each a legitimate, different answer.
8. **Ranks every candidate by that real confidence score** — the actual point of the exercise, replacing the old rough pre-filter (which now only helps decide *what to download* when there are more candidates than the safety limit allows).

## What's included

- A permanent record of every run: the source video, every candidate, every downloaded file's storage location and content fingerprint, every individual comparison made, and the final scores.
- Download-everything-first behavior, with a safety cap that's adjustable via settings.
- Six individual comparison signals computed today: title match, description match, hashtag overlap, creator-handle match (correctly matching handles *across platforms*, e.g. knowing a TikTok account and a YouTube channel belong to the same creator), timing/duration match, and thumbnail visual similarity.
- A six-way final verdict per candidate (official / likely official / likely repost / possible repost / unrelated / not enough information), with built-in safety rules — e.g., a single visual thumbnail match alone can never be enough to call something a confirmed repost.
- A separate "is this worth reaching out about" score, kept deliberately independent from the confidence score, so a certain-but-worthless finding never gets inflated by a false confidence number.
- A command that runs the whole pipeline and prints back a ranked table read straight from the database, so what's on screen always matches what's actually stored.

## What's NOT included yet

- Deeper video analysis — comparing actual video frames, audio fingerprints, and burned-in on-screen text — is a bigger future upgrade that needs extra tools installed on the server. The groundwork for it is already in place and ready to receive that data when it's built.
- Instagram and Facebook aren't wired into this record-keeping yet — same approach, planned for later.
- No results are shown in a web page yet — everything lives in the database, inspected directly for now.

## Where to look in the code

- `app/persistence/repo.py` — every database write goes through here.
- `app/pipeline/orchestrator.py` — the conductor: runs the whole process end to end and ties everything together.
- `scripts/analyze_and_store.py` — the runnable command: give it a YouTube link, get a job ID and a ranked table read back from the database.

## How it was verified

- Ran the complete process against a real YouTube video and inspected the database directly afterward: one tracking record for the run, one record per candidate found, one record per downloaded file (with its real storage location and content fingerprint), a full breakdown of every individual comparison made, and a final ranked list by real confidence score.
- Confirmed every downloaded file in storage is a genuine, working video — checked its first few bytes by hand — and that its stored fingerprint matches the actual file content.
- Confirmed re-running the same video link doesn't create duplicate source-video records — it correctly reuses the existing one.
- Found and fixed three real, non-obvious bugs during this verification, not hypothetical ones:
  - A database library quirk that silently returned stale, outdated information after updating a record instead of the fresh version — would have caused the system to think an update happened when it actually didn't take.
  - A numeric type mismatch that caused the visual-thumbnail comparison to crash the storage step for every single candidate on the first real run — plus a related, more serious issue it exposed: one candidate's failure was silently preventing every candidate after it in the same run from being saved at all. Both fixed and re-verified.
  - The video-download tool reports a creator's account name completely differently for different platforms — for TikTok it was accidentally using a meaningless internal number instead of the actual account name, which meant a real official account was never being recognized as such. Found by directly inspecting the raw data, fixed, and confirmed by re-running: the same official videos now correctly show a perfect creator-name match.
- All automated checks (121 tests, code style, type-safety) pass clean.
