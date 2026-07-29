# 10 — Scale discovery to ~500 candidates/run, download+persist everything, durable Docker data

**Completed:** 2026-07-28 · **Related plan:** [Docs/Plans/09-scale-discovery-and-persistence.md](../Plans/09-scale-discovery-and-persistence.md)

## What this is

A single analysis run now searches TikTok with 5 AI-generated queries, each aiming
for ~100 results (roughly 500 candidate videos total instead of 5), downloads and
scores every one of them, and — separately — the database and downloaded video files
now live in a folder on disk that survives tearing the Docker containers down and
back up.

## Why it was built

The pipeline was finding almost nothing per run: each of the 5 search queries only
ever looked at the first page of results and kept 10, and after filtering/deduping
only the first 5 candidates were ever actually processed. Everything after that —
downloading, scoring, classifying — only ever saw 5 videos, no matter how many real
reposts existed. Separately, the database and downloaded videos were stored in
Docker's own internal storage areas, which get wiped if a container is removed and
recreated — a real risk once runs started producing meaningful amounts of data worth
keeping.

## How it works

- **Search now turns pages.** Each of the 5 search queries keeps asking the search
  engine for another page of results until it has ~100, or the engine runs out of new
  results to give.
- **Every candidate found gets processed, not just the first 5.** The pipeline pulls
  the video's details, downloads the actual video file, and scores it against the
  original — for all ~500 candidates, not a handful.
- **It's done in organized batches, not one at a time.** Roughly 10 candidates are
  looked up at once, then a smaller number downloaded at once (video platforms rate-
  limit aggressively), and everything is saved to the database in chunks as it goes —
  so if the process is interrupted partway through, nothing already done is lost.
- **A run can be resumed.** If a run is interrupted, running it again with `--resume`
  picks up exactly where it left off instead of starting over from zero.
- **More detail is captured per video.** View count, like count, comment count, and
  share count are now reliably captured for every candidate (previously comments/
  shares were often missing), plus the video's title, caption, creator name, and sound
  name are all stored as their own database columns — easy to sort and filter without
  digging through raw data.
- **Scoring got two real improvements.** Hashtag matching now learns, from the videos
  found in that specific run, which hashtags are common junk (like `#fyp`) versus
  genuinely rare and meaningful — previously every hashtag was treated as equally
  important. And the "is this worth following up on" score now factors in comment and
  share counts, not just views and likes.
- **The database and downloaded videos now live in a real folder** (`./data/` in the
  project) instead of Docker's hidden internal storage. Removing and recreating the
  Docker containers no longer risks losing any of it — this was tested directly:
  existing data was moved into the new folder, the containers were fully torn down
  including their internal storage, brought back up, and all the data was still there.
- **A database browser (pgAdmin) is now included** in the Docker setup, pre-configured
  to connect to the project's database — no separate install needed to look at the
  data directly.

## What's included

- 5 AI-generated search queries per run, each paging through search results to reach
  ~100 (falls back to simpler rule-based queries if the AI is unavailable, same as
  before).
- Every discovered candidate (up to 500 per run) gets downloaded, its details
  captured, and scored — not just the first 5.
- Comment and share counts, plus title/caption/creator/sound, are captured reliably
  and stored in their own searchable database columns.
- A run that gets interrupted can be resumed from where it stopped.
- Hashtag-overlap scoring is now smarter about which hashtags actually mean
  something, and the "worth following up on" score accounts for comments and shares.
- Postgres, the downloaded videos (MinIO), and a new pgAdmin database browser all
  store their data in a folder on disk (`./data/`) that survives removing and
  recreating the Docker containers.

## What's NOT included yet

- Instagram and Facebook are still not wired in (TikTok only, same as before) — the
  code was made generic enough to add them later without a rewrite.
- If the search engine still can't reach ~100 results per query even with page-
  turning turned on, there's a documented fallback approach (browsing TikTok directly
  by hashtag/sound) that wasn't built yet — only worth building if real runs show it's
  actually needed.
- Old downloaded videos still aren't automatically cleaned up after their retention
  period — that was already a gap before this work and remains one.
- One configuration file for the search engine (`searxng/settings.yml`) needed a
  small change to support page-turning reliably at this volume, but it's owned by a
  different user account on this machine and couldn't be edited automatically — see
  "Where to look in the code" below for what needs to change and how.

## Where to look in the code

- `app/pipeline/orchestrator.py` — the whole pipeline, now split into clear stages
  (search → discover → hydrate → download → score → finish).
- `app/pipeline/batching.py` — the "do several things at once, safely" helper every
  stage uses.
- `app/discovery/serp/searxng.py` — the page-turning search logic.
- `app/database_models.py` / `alembic/versions/0012029c4e4d_...py` — the new columns
  and the "what stage is this candidate at" tracking.
- `docker-compose.yml` / `docker/pgadmin/servers.json` — the durable storage folders
  and the new database-browser container.
- **Still needs a manual step:** `searxng/settings.yml` needs `limiter: false` and
  `search.max_page: 0` added under `server:`/`search:` respectively. Run
  `sudo chown -R $USER:$USER searxng/` first, since that folder is currently owned by
  a different local user on this machine.

## How it was verified

- Ran a real analysis end-to-end against the updated pipeline; watched the logs show
  each search query's actual result count, the funnel of raw hits down to real
  candidates, and progress through hydration/download/scoring in batches.
- Directly tested that the database and video files survive removing the Docker
  containers: migrated the existing data into the new storage folder, tore the
  containers all the way down (including their internal storage), brought them back
  up, and confirmed the same data was still there — same database version, same
  video files in the same place.
- Confirmed the new database browser (pgAdmin) starts up and can reach the database.
- Full automated test suite: 213 tests pass, 0 failures, including new tests for the
  search page-turning behavior, the "do several things safely" batch helper, and the
  new pipeline stages (including catching a subtle timing bug where the database's
  "created at" timestamp couldn't be trusted to tell results apart within the same
  search, since it fixed during writing tests for it).
