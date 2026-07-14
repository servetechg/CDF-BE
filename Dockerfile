# syntax=docker/dockerfile:1
#
# One codebase, three process entrypoints. Two build targets:
#
#   runtime -> `api` and `worker`. Lean: no torch, no ffmpeg. The CMD is
#              overridden per process in docker-compose.yml.
#   media   -> `media-worker` only. Adds the ffmpeg + fpcalc system binaries and
#              the [media] extra (Whisper, PaddleOCR, videohash, Chromaprint).
#
# They are split because the media dependencies are gigabytes that the API never
# imports. Same source, same migrations — only the dependency closure differs.
#
# Build:  docker build --target runtime -t cdf-api .
#         docker build --target media   -t cdf-media .

ARG PYTHON_VERSION=3.12-slim

# ---- Builder: resolve + install the base deps into a venv with uv -----------
FROM python:${PYTHON_VERSION} AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Dependencies first (cached layer), without the project code.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev

# Now add the project source and install it.
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# ---- Runtime: `api` (process 1) + `worker` (process 2) ---------------------
FROM python:${PYTHON_VERSION} AS runtime

RUN groupadd --system app && useradd --system --gid app --create-home app
WORKDIR /app

COPY --from=builder --chown=app:app /app /app
ENV PATH="/app/.venv/bin:$PATH" \
    PORT=8000

USER app
EXPOSE 8000

# Process 1. Overridden in compose for process 2:
#   arq app.workers.main.WorkerSettings
CMD ["api"]

# ---- Media builder: base + [ml] + [media] extras ----------------------------
FROM builder AS media-builder

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra ml --extra media

# ---- Media runtime: `media-worker` (process 3) ------------------------------
FROM python:${PYTHON_VERSION} AS media

# ffmpeg  -> ffprobe, keyframe extraction, PCM WAV for Whisper
# fpcalc  -> Chromaprint acoustic fingerprints. Shipped as libchromaprint-tools;
#            it depends on ffmpeg, so treat it as LGPL-2.1.
# libgl / libglib -> PaddleOCR's OpenCV runtime needs these even headless.
RUN apt-get update && apt-get install --no-install-recommends -y \
        ffmpeg \
        libchromaprint-tools \
        libgl1 \
        libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system app && useradd --system --gid app --create-home app
WORKDIR /app

COPY --from=media-builder --chown=app:app /app /app

# Model weights (MiniLM, PP-OCRv4, faster-whisper) download on first use into
# this cache. Mount it as a volume in compose, or every container restart
# re-downloads hundreds of megabytes.
ENV PATH="/app/.venv/bin:$PATH" \
    HF_HOME=/home/app/.cache/huggingface \
    XDG_CACHE_HOME=/home/app/.cache
RUN mkdir -p /home/app/.cache && chown -R app:app /home/app/.cache

USER app

# Process 3. Concurrency 1 belongs in WorkerSettings, not here.
CMD ["arq", "app.workers.media.WorkerSettings"]
