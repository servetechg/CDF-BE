# Docker

One image, three entrypoints. Two build targets, because the media dependencies
are gigabytes the API never imports.

| Service | Build target | Queue | Sizing |
|---|---|---|---|
| `api` | `runtime` | — | ~0.5 vCPU / 512 MB–1 GB |
| `worker` | `runtime` | default | ~1–2 vCPU / 2 GB |
| `media-worker` | `media` | `media` only, concurrency 1 | ~2–4 vCPU / 4–8 GB + scratch disk |

## Compose profiles

A bare `docker compose up` deliberately does **not** build the multi-gigabyte
media image. Opt into what you need:

```bash
cp .env.example .env

# Infra only — what you want when running the app on the host with `uv run api`
docker compose up -d postgres redis minio minio-init pgadmin

# The API against that infra
docker compose up -d api

# + the default queue worker
docker compose --profile workers up -d

# + SearXNG (the search workhorse)
docker compose --profile search up -d

# + the media pipeline. Slow first build: ffmpeg, fpcalc, torch, Paddle.
docker compose --profile media up -d
```

## Migrations

```bash
# From the host
uv run alembic upgrade head

# Inside the container
docker compose exec api alembic upgrade head
```

## File ownership

The containers run as `${HOST_UID:-1000}:${HOST_GID:-1000}` so anything written
to a bind mount is owned by you, not the image's `app` user. If `id -u` shows
something other than 1000, set `HOST_UID` / `HOST_GID` in `.env`.

## Durable data (Docs/Plans/09)

`postgres` and `minio` store their data in **bind mounts** under
`${DATA_DIR:-./data}` (`./data/postgres`, `./data/minio`), not named volumes —
so `docker compose down -v` or a stray `docker volume prune` cannot delete
either. **Back up by copying `./data`.**

`pgadmin` (data at `./data/pgadmin`, pre-wired to the compose Postgres via
`docker/pgadmin/servers.json`) needs its bind mount owned by the image's fixed
uid — a named volume would have hidden this requirement:

```bash
mkdir -p data/postgres data/minio data/pgadmin
docker run --rm -v "$PWD/data/pgadmin":/data alpine chown -R 5050:5050 /data
```

(That `docker run` trick — chowning through a throwaway container — also works
without host `sudo`, as long as your user is in the `docker` group.)

`minio-init` runs once on `docker compose up` and creates the app's bucket
(`mc mb --ignore-existing`) — nothing in the application code ever calls
`create_bucket`, so a fresh `./data/minio` 404s on the first upload without it.

**Migrating existing data from the old named volumes** (only needed once, if
upgrading from before this change):

```bash
docker compose down   # not -v — the old named volumes must survive this step
mkdir -p data/postgres data/minio data/pgadmin
docker run --rm -v cdf-backend_postgres_data:/from -v "$PWD/data/postgres":/to \
  alpine sh -c 'cd /from && cp -a . /to'
docker run --rm -v cdf-backend_minio_data:/from -v "$PWD/data/minio":/to \
  alpine sh -c 'cd /from && cp -a . /to'
docker run --rm -v "$PWD/data/pgadmin":/data alpine chown -R 5050:5050 /data
docker compose up -d postgres minio minio-init pgadmin
```

Ownership notes: `data/postgres` ends up owned by alpine's postgres uid (70) —
reading it from the host needs `sudo`, that's expected, Postgres's entrypoint
manages it. `data/minio` ends up root-owned (MinIO runs as root in-container).
Only `data/pgadmin` needs the explicit chown above.

## Other volumes worth knowing about

- `model_cache` — MiniLM, PP-OCRv4, and faster-whisper weights download on first
  use. Without this volume, every `media-worker` restart re-downloads hundreds
  of megabytes. Safe to lose (pure cache).
- `media_scratch`, `worker_scratch` — FFmpeg/yt-dlp working space (`TMPDIR` is
  pointed here so downloads don't land in the container's writable layer — see
  Docs/Plans/09). Contents are deleted after every job, **on success and on
  failure** — a crashed job must not leave someone's video sitting on disk.
  Safe to lose.

## SearXNG needs two manual steps

JSON output is off by default and the SERP backend requires it, and reliable
pagination (Docs/Plans/09 — ~100 results/query via `pageno`) needs the bot
limiter disabled and the page-depth cap removed. In `./searxng/settings.yml`:

```yaml
server:
  limiter: false   # blocks programmatic format=json once request volume picks up
search:
  formats:
    - html
    - json
  max_page: 0        # removes SearXNG's own pagination depth cap
```

Upstream engines CAPTCHA datacenter IPs, so where SearXNG runs in production
matters a great deal — which is also why the deploy target is Hetzner/DO rather
than a hyperscaler, whose IP ranges YouTube blocks hardest.
