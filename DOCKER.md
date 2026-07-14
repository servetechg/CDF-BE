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
docker compose up -d postgres redis minio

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

## Volumes worth knowing about

- `model_cache` — MiniLM, PP-OCRv4, and faster-whisper weights download on first
  use. Without this volume, every `media-worker` restart re-downloads hundreds
  of megabytes.
- `media_scratch` — FFmpeg working space. Its contents are deleted after every
  job, **on success and on failure** — a crashed job must not leave someone's
  video sitting on disk. The volume only keeps that churn off the image layer.
- `postgres_data`, `minio_data` — the actual state. Back these up.

## SearXNG needs one manual step

JSON output is off by default and the SERP backend requires it. In
`./searxng/settings.yml`:

```yaml
search:
  formats:
    - html
    - json
```

Upstream engines CAPTCHA datacenter IPs, so where SearXNG runs in production
matters a great deal — which is also why the deploy target is Hetzner/DO rather
than a hyperscaler, whose IP ranges YouTube blocks hardest.
