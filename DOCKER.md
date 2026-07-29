# Docker — what each container is, where its data lives, how to read its logs

Start here if you're wondering "which container does what?" or "where did my
videos go?".

---

## 1. The containers at a glance

| Container | What it's for | Where its data lives | Open it at |
|---|---|---|---|
| **postgres** | The database. Every run, search, candidate video, score. | `./data/postgres` | `localhost:5433` |
| **minio** | Object storage — **the actual downloaded video files**. | `./data/minio` | http://localhost:9001 |
| **minio-init** | Runs once at startup, creates the storage bucket, exits. Not a long-running service. | — | — |
| **pgadmin** | Web UI for browsing the database without installing anything. | `./data/pgadmin` | http://localhost:5050 |
| **redis** | Job queue for background workers. Not durable, safe to lose. | (in-memory) | `localhost:6379` |
| **searxng** | The search engine the pipeline queries to find candidate videos. | `./searxng` (config only) | http://localhost:8888 |
| **api** | The FastAPI HTTP service. | — | http://localhost:8000 |
| **worker** | Runs analysis jobs in the background (the `analyze_url` task). | — | — |
| **media-worker** | Heavy CPU work (ffmpeg/ML). Currently unimplemented stubs. | — | — |

> For day-to-day development you usually only need:
> `postgres`, `minio`, `minio-init`, `pgadmin`, `searxng` — and run the app
> itself on your host with `uv run`, not in Docker.

---

## 2. Where the downloaded videos actually are

**Short answer:** in MinIO, browsable at **http://localhost:9001**
(login `minioadmin` / `minioadmin`), bucket **`cdf-media`**.

The object key layout is one folder per analysis run:

```
cdf-media/
  candidates/
    49a2bcf74cc0405b809b704817ba210c/     <- the analysis run id (hex, no dashes)
      7107218740269354246-6291abf1.mp4    <- {tiktok_video_id}-{sha256[:8]}.mp4
      7630300779357687047-cf9c64d1.mp4
```

### ⚠️ The files on disk are NOT directly playable

`./data/minio/...` is MinIO's **internal** storage format. Each `.mp4` there is
actually a *directory* containing an `xl.meta` file plus the raw chunk — double-
clicking it will not play anything. Always go through MinIO to get a real file.

**Three ways to get a playable video:**

```bash
# 1. Browser (easiest) — click through and hit Download
open http://localhost:9001        # login: minioadmin / minioadmin

# 2. Copy ONE video out to your machine
docker run --rm --network cdf-backend_default \
  -e MC_HOST_local="http://minioadmin:minioadmin@minio:9000" \
  -v "$PWD/exported":/out minio/mc:latest \
  cp local/cdf-media/candidates/<RUN_ID_HEX>/<FILE>.mp4 /out/

# 3. Copy an ENTIRE run's videos out
docker run --rm --network cdf-backend_default \
  -e MC_HOST_local="http://minioadmin:minioadmin@minio:9000" \
  -v "$PWD/exported":/out minio/mc:latest \
  cp --recursive local/cdf-media/candidates/<RUN_ID_HEX>/ /out/
```

**Listing what's stored:**

```bash
# every file, with sizes
docker run --rm --network cdf-backend_default \
  -e MC_HOST_local="http://minioadmin:minioadmin@minio:9000" \
  minio/mc:latest ls --recursive local/cdf-media/

# just the total size
docker run --rm --network cdf-backend_default \
  -e MC_HOST_local="http://minioadmin:minioadmin@minio:9000" \
  minio/mc:latest du local/cdf-media/
```

### Finding the file that belongs to a specific candidate

The database stores the exact object key in `downloaded_videos.storage_key`:

```sql
select c.video_url, d.storage_key, d.size_bytes
from downloaded_videos d
join candidate_videos c on c.id = d.candidate_video_id
where c.analysis_run_id = '<run-id>'
order by c.confidence desc nulls last;
```

---

## 3. Reading logs — per container

```bash
# Follow one container live (Ctrl+C stops watching, NOT the container)
docker compose logs -f postgres
docker compose logs -f minio
docker compose logs -f pgadmin
docker compose logs -f searxng
docker compose logs -f worker
docker compose logs -f api

# Last 50 lines only, no follow
docker compose logs --tail=50 postgres

# Everything, all containers, interleaved
docker compose logs -f

# Only since a time
docker compose logs --since 10m worker

# Did minio-init create the bucket? (it exits after running, so check its log)
docker compose logs minio-init
```

**The pipeline's own logs are NOT in Docker** when you run it with `uv run` on
the host — they go to your terminal and to `./logs/cdf.log`:

```bash
tail -f logs/cdf.log

# Watch just the pipeline milestones during a run
tail -f logs/cdf.log | grep -E "queries.source|serp.query.yield|candidates.funnel|hydrate.batch|download.batch|score.batch|analysis.done"
```

---

## 4. Everyday commands

```bash
cp .env.example .env        # first time only

# Start what you need for local dev
docker compose up -d postgres redis minio minio-init pgadmin
docker compose --profile search up -d searxng

# What's running, and is it healthy?
docker compose ps

# Stop (keeps all data)
docker compose stop

# Start again after stop (fast, no rebuild)
docker compose start

# Remove containers (data still safe — it's in ./data)
docker compose down

# Remove containers + throwaway caches. ./data is a BIND MOUNT and is NOT
# touched, so your database and videos survive this. See section 5.
docker compose down -v
```

### Optional services (behind profiles, so they don't start by default)

```bash
docker compose --profile search up -d      # searxng
docker compose --profile workers up -d     # background job worker
docker compose --profile media up -d       # heavy ML image (slow first build)
```

---

## 5. Why your data is safe (and how to back it up)

`postgres`, `minio`, and `pgadmin` use **bind mounts** into `./data/`, not
Docker named volumes. This is deliberate: `docker compose down -v` and
`docker volume prune` **cannot** delete them.

```
./data/postgres    the database
./data/minio       the downloaded video files
./data/pgadmin     pgAdmin's saved connections
```

**Backup = copy the folder.** (Stop the stack first so Postgres isn't mid-write.)

```bash
docker compose stop
tar czf cdf-backup-$(date +%F).tar.gz data/
docker compose start
```

The remaining named volumes (`model_cache`, `media_scratch`, `worker_scratch`)
are pure caches and scratch space — safe to lose, which is why `down -v`
removing them is harmless.

### First-time setup of the data folders

```bash
mkdir -p data/postgres data/minio data/pgadmin
# pgAdmin's image runs as uid 5050 and will refuse to start otherwise:
docker run --rm -v "$PWD/data/pgadmin":/data alpine chown -R 5050:5050 /data
```

Ownership afterwards is expected to look "wrong" and is fine:
`data/postgres` ends up owned by uid 70 (Postgres manages it, reading it from
the host needs `sudo`), `data/minio` ends up root-owned. Only `data/pgadmin`
needs that manual chown.

---

## 6. Clearing data for a fresh run

```bash
# Wipe the database only (keeps video files — they become orphaned)
docker compose exec postgres psql -U cdf -d cdf -c \
  "TRUNCATE youtube_videos, analysis_runs, searches, search_results,
            candidate_videos, downloaded_videos, match_signals
   RESTART IDENTITY CASCADE;"

# Wipe the downloaded videos too (do BOTH for a truly clean slate)
docker run --rm --network cdf-backend_default \
  -e MC_HOST_local="http://minioadmin:minioadmin@minio:9000" \
  minio/mc:latest rm --recursive --force local/cdf-media/candidates/
```

Schema/migrations are unaffected by the above — `TRUNCATE` empties tables but
keeps their structure, so there's no need to re-run Alembic.

---

## 7. Migrations

```bash
uv run alembic upgrade head              # from the host
docker compose exec api alembic upgrade head   # from inside the container

uv run alembic current                   # which migration am I on?
uv run alembic check                     # does the DB match the code's models?
```

---

## 8. SearXNG needs two settings

JSON output is off by default and the search backend requires it; reliable deep
pagination (~100 results/query) additionally needs the bot limiter off and the
page cap removed. In `./searxng/settings.yml`:

```yaml
server:
  limiter: false     # otherwise it blocks our format=json requests at volume
search:
  formats: [html, json]
  max_page: 0        # otherwise deep pagination is capped
```

If that file is owned by another user and you can't edit it:

```bash
sudo chown -R $USER:$USER searxng/
```

Upstream engines CAPTCHA datacenter IPs, so where SearXNG runs in production
matters a great deal — which is why the deploy target is Hetzner/DO rather than
a hyperscaler, whose IP ranges get blocked hardest.

---

## 9. Build targets (for the app containers)

One image, two targets — the media dependencies are gigabytes the API never
imports.

| Service | Build target | Queue | Rough sizing |
|---|---|---|---|
| `api` | `runtime` | — | ~0.5 vCPU / 512 MB–1 GB |
| `worker` | `runtime` | default | ~1–2 vCPU / 2 GB |
| `media-worker` | `media` | `media` only, concurrency 1 | ~2–4 vCPU / 4–8 GB + scratch disk |

The isolation is by **queue**, not by service: a 20-minute Whisper job must
never be able to block an interactive analysis.

The containers run as `${HOST_UID:-1000}:${HOST_GID:-1000}` so anything they
write is owned by you. If `id -u` shows something other than 1000, set
`HOST_UID`/`HOST_GID` in `.env`.
