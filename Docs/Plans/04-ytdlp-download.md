# Plan 04 — yt-dlp video download (fixes the CDN "Access Denied" blocker)

**Status:** 🟢 Done · **Belongs to:** Phase 4 (media) · Scope agreed with owner.

## Completion notes

Implemented as specced, and the fix is confirmed for real: downloaded a live
TikTok video (`@rickastleyofficial`) to a 1.9MB file, verified byte-for-byte in
MinIO that it starts with a genuine `ftyp` MP4 box (not the 504-byte "Access
Denied" HTML page from Plan 03's manual-download attempt). `--info-only` also
confirmed: real title, 2.6M views, 706K likes pulled straight from TikTok.

One real bug found and fixed during verification, not hypothetical:

- **The self-heal update mechanism silently failed 100% of the time, in every
  environment this project actually runs in.** `ensure_latest()` originally
  ran `python -m pip install -U --pre yt-dlp[default]`. This project's venv is
  `uv`-managed, and **uv-created venvs do not ship `pip`** — confirmed with
  `python -m pip` failing "No module named pip." Worse: the production
  Dockerfile's `runtime` stage only copies `/app` (the venv) from the builder
  stage, never the `uv` binary itself — so neither `pip` nor `uv` would be
  present in the actual deployed container either. This wasn't a local-only
  quirk; the entire "detect breakage → update → retry" feature the owner asked
  for was non-functional as originally written. Fixed by trying `uv pip
  install` first (found via `shutil.which`, matches this project's own
  tooling) and falling back to `python -m pip` for environments where pip
  exists but uv doesn't. Verified for real: a scheduled run actually bumped
  yt-dlp from `2026.07.04` to a real pulled nightly (`2026.07.14.233956`).
  Failure logging was also improved to capture the actual subprocess stderr
  (truncated to 2000 chars) instead of just an exit code, so a future failure
  is debuggable from the logs alone.
- Docker-image durability (the venv/pip-install being ephemeral in an
  immutable container unless on a writable volume) remains a documented,
  intentionally out-of-scope limitation — the fix above makes the mechanism
  *work*, not necessarily *durable* across container restarts without further
  infra (a scheduled image rebuild, as already noted in `ensure_latest`'s
  docstring).

Depended on Plan 05 landing first for `app.infra.logging`; both were
implemented together in the same pass.

## Context

Plan 03's live testing exposed a hard blocker: when we found a TikTok video's
direct CDN URL and tried to download it ourselves, TikTok's CDN returned
**"Access Denied"** (a 504-byte HTML error page, not video bytes) — the signed
URL is hotlink-protected, bound to a `Referer` header, browser impersonation,
and sometimes cookies our plain downloader didn't send. We also hit unusable
`blob:` MediaSource URLs.

**yt-dlp solves exactly this.** For a TikTok/IG/FB URL it resolves the real
media URL *and* attaches the correct `Referer`/`User-Agent`/cookies, impersonates
a browser at the TLS level (via `curl_cffi`, already installed), and auto-solves
TikTok's WAF proof-of-work challenge. It handles HLS/DASH merging via ffmpeg.
It is **Unlicense (public domain)** — zero legal friction — and is already
installed in our venv (`yt_dlp 2026.07.04`).

**Deliverable:** a runnable terminal command that, given a real TikTok URL,
downloads the actual video file into object storage (MinIO) — proving the
blocker is fixed — plus a metadata-extraction path. Built platform-agnostically
(yt-dlp auto-detects the site), verified on TikTok; Instagram/Facebook work the
same way once a cookie file + ffmpeg are provided.

### Assessment recap (why this tool, honestly)
- **Value / reuse:** extremely high — yt-dlp owns all the CDN/header/
  impersonation/HLS logic. We write ~one wrapper module of glue and reimplement
  none of it.
- **Cons:** social extractors are **fragile** (README recommends the nightly
  channel); IG/FB need cookies + ffmpeg; it's synchronous/not-thread-safe; using
  it against these sites is a **ToS breach** (§9) with IP-block risk.
- **Safety:** low supply-chain risk (huge, scrutinized, public-domain); we
  disable remote JS components (not needed for our platforms); we keep a runtime
  kill-switch.

### Decisions locked with the owner
1. **Kept `ENABLE_YTDLP`, default ON** — zero-config by default, but a one-line
   kill-switch remains. Flips the design doc default OFF→ON: a documented §9
   escalation from "metadata-only" to "real downloads."
2. **TikTok first** (no cookies, no ffmpeg; works on this host today).
3. **Nightly channel.**
4. **Self-healing: scheduled + update-on-failure.**

### Key design choice: call yt-dlp as a SUBPROCESS, not in-process
The confirmed "detect breakage → update → retry" requirement drives this. pip-
installed yt-dlp **cannot self-update in-process** (Python caches imported
modules), so an update-on-failure retry in the same process wouldn't use the new
code. Running `python -m yt_dlp` in a subprocess means **each call is a fresh
Python process that imports whatever version is currently installed** — so after
a `pip -U`, the very next retry self-heals immediately. It also sidesteps
yt-dlp being blocking/not-thread-safe and isolates a crashing extractor. Cost:
we parse `-J` JSON instead of a live dict. Worth it.

## Reuse (already present — do not reinvent)
- `curl_cffi 0.15.0` (via Crawlee) → impersonation works now.
- `yt_dlp 2026.07.04` installed → `python -m yt_dlp` runs today.
- `app/scraping/download.py::_s3_client()` — factor out a shared `upload_file_to_storage(local_path, key)`.
- `settings.media_max_upload_bytes` → `--max-filesize`.
- `app/platforms/base.py::RawObservation` — the metadata rung's return shape.

---

## Step 0 — Save the plan
This file is `Docs/Plans/04-ytdlp-download.md`; add its row to `Docs/Plans/README.md`.

## Step 1 — Dependency (`pyproject.toml`)
Add to the existing `scraping` extra:
```toml
scraping = [
    "crawlee[parsel,curl-impersonate,playwright]>=1.8,<2",
    # yt-dlp: real video download from TikTok/IG/FB. Unlicense (public domain).
    # Kept current via the self-heal job (Step 6), which pulls the nightly.
    "yt-dlp[default]>=2025.1",
]
```
`[default]` pulls brotli/certifi/mutagen/pycryptodomex/requests/websockets. We do
NOT need a JS runtime (`yt-dlp-ejs`, for YouTube signatures) — TikTok/IG/FB don't
use it and we pass `--no-remote-components`.

## Step 2 — Config (`app/config.py` + `.env.example`)
```python
# --- Compliance toggles ---
enable_ytdlp: bool = True  # CHANGED OFF->ON: kill-switch, defaults on (owner decision, §9 escalation)

# --- yt-dlp (Docs/Plans/04-ytdlp-download.md) ---
ytdlp_impersonate_target: str = "chrome"   # curl_cffi target; --impersonate
ytdlp_cookiefile: str = ""                 # Netscape cookie file path (IG/FB; not TikTok)
ytdlp_format: str = "bv*+ba/b"             # picks the single progressive MP4 for TikTok
ytdlp_auto_update: bool = True             # update-on-failure + scheduled self-heal
ytdlp_timeout_seconds: int = 300
ffmpeg_location: str = ""                  # empty = find on PATH; only for IG/FB HLS/DASH
```
Mirror in `.env.example`; `ENABLE_YTDLP=true`, and flipping it off is the
kill-switch. Verify no test asserts `enable_ytdlp is False`
(`tests/test_adapters/test_compliance.py` asserts only `ENABLE_INSTAGRAPI`).

## Step 3 — Refactor upload helper (`app/scraping/download.py`)
```python
async def upload_file_to_storage(local_path: str, object_key: str) -> None:
    """Upload a local file to `object_key` in OBJECT_STORAGE_BUCKET."""
    await asyncio.to_thread(
        _s3_client().upload_file, local_path, settings.object_storage_bucket, object_key
    )
```
Rewrite `download_to_storage`'s final upload line to call it (behavior identical).

## Step 4 — The yt-dlp wrapper (`app/platforms/ytdlp.py`, new — the ONLY yt-dlp module)
```python
"""The single wrapper around yt-dlp. See Docs/Plans/04-ytdlp-download.md.

yt-dlp runs as a SUBPROCESS (`python -m yt_dlp`): each call is a fresh Python
that imports whatever version is installed, so update-on-failure self-heals
immediately; it also sidesteps yt-dlp being blocking/not-thread-safe and
isolates crashes. All yt-dlp usage lives here (§3 blast radius, §9 ToS tier,
gated by ENABLE_YTDLP). Logging: emits the ytdlp.* events in Plan 05.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass

from app.config import settings
from app.infra.logging import get_logger
from app.scraping.download import upload_file_to_storage

log = get_logger(__name__)


class YtdlpError(Exception): ...
class YtdlpDisabled(YtdlpError): ...


def _require_enabled() -> None:
    if not settings.enable_ytdlp:
        raise YtdlpDisabled("yt-dlp is disabled (ENABLE_YTDLP=false)")


def _base_argv() -> list[str]:
    argv = [
        sys.executable, "-m", "yt_dlp",
        "--ignore-config", "--no-warnings", "--no-progress", "--no-playlist",
        "--no-remote-components",              # never fetch/run remote JS
        "--impersonate", settings.ytdlp_impersonate_target,
    ]
    if settings.ytdlp_cookiefile:
        argv += ["--cookies", settings.ytdlp_cookiefile]
    if settings.ffmpeg_location:
        argv += ["--ffmpeg-location", settings.ffmpeg_location]
    return argv


async def _run(argv: list[str], timeout: float) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise YtdlpError(f"yt-dlp timed out after {timeout}s")
    return proc.returncode or 0, out, err


async def _run_with_selfheal(argv: list[str]) -> tuple[int, bytes, bytes]:
    """Run yt-dlp; on failure, if auto-update is on, pip-update to the latest
    nightly and retry ONCE (the fresh subprocess imports the new version)."""
    code, out, err = await _run(argv, settings.ytdlp_timeout_seconds)
    if code != 0 and settings.ytdlp_auto_update:
        log.warning("ytdlp.selfheal.triggered", exit_code=code)
        await ensure_latest()
        code, out, err = await _run(argv, settings.ytdlp_timeout_seconds)
    return code, out, err


async def extract_info(url: str) -> dict:
    """Metadata only (`-J --skip-download`). Raises YtdlpError on failure."""
    _require_enabled()
    log.info("ytdlp.extract.start", url=url)
    code, out, err = await _run_with_selfheal(_base_argv() + ["-J", "--skip-download", url])
    if code != 0:
        msg = err.decode(errors="replace").strip() or f"exit {code}"
        log.error("ytdlp.extract.fail", url=url, error=msg)
        raise YtdlpError(msg)
    info = json.loads(out)
    log.info("ytdlp.extract.ok", url=url, video_id=info.get("id"), title=info.get("title"))
    return info


@dataclass
class DownloadResult:
    storage_key: str
    size_bytes: int
    video_id: str
    ext: str


async def download_to_storage(url: str, prefix: str = "ytdlp") -> DownloadResult:
    """Download the real video file to a temp dir (yt-dlp handles CDN headers,
    impersonation, HLS/DASH+ffmpeg), then upload to `tmp/{prefix}/...` in MinIO.
    Size-capped via --max-filesize. Raises YtdlpError on failure."""
    _require_enabled()
    log.info("ytdlp.download.start", url=url)
    tmpdir = tempfile.mkdtemp(prefix="ytdlp-")
    try:
        argv = _base_argv() + [
            "-f", settings.ytdlp_format,
            "--max-filesize", str(settings.media_max_upload_bytes),
            "-P", tmpdir, "-o", "%(id)s.%(ext)s",
            "--no-simulate", "--print", "after_move:filepath",
            url,
        ]
        code, out, err = await _run_with_selfheal(argv)
        if code != 0:
            msg = err.decode(errors="replace").strip() or f"exit {code}"
            log.error("ytdlp.download.fail", url=url, error=msg)
            raise YtdlpError(msg)
        lines = out.decode().strip().splitlines()
        filepath = lines[-1] if lines else ""
        if not filepath or not os.path.exists(filepath):
            log.error("ytdlp.download.fail", url=url, error="no file produced")
            raise YtdlpError("no file produced (exceeded size cap or no downloadable formats)")
        name = os.path.basename(filepath)
        key = f"tmp/{prefix}/{name}"
        await upload_file_to_storage(filepath, key)
        size = os.path.getsize(filepath)
        log.info("ytdlp.download.ok", url=url, storage_key=key, size_bytes=size)
        return DownloadResult(
            storage_key=key, size_bytes=size,
            video_id=os.path.splitext(name)[0], ext=os.path.splitext(name)[1].lstrip("."),
        )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


async def ensure_latest() -> bool:
    """Best-effort pip-update yt-dlp to the latest NIGHTLY. Never raises.

    NOTE: in an immutable container this write is ephemeral (lost on restart)
    unless the venv sits on a writable volume; the durable container story is a
    scheduled image rebuild. On a VPS/dev venv it persists."""
    argv = [sys.executable, "-m", "pip", "install", "-U", "--pre", "yt-dlp[default]"]
    try:
        code, _out, _err = await _run(argv, timeout=300)
    except YtdlpError:
        log.error("ytdlp.update.fail", error="timeout")
        return False
    (log.info if code == 0 else log.error)("ytdlp.update.ok" if code == 0 else "ytdlp.update.fail", exit_code=code)
    return code == 0
```

## Step 5 — Make the hydration rung real (`app/platforms/hydration/ytdlp.py`)
```python
from datetime import UTC, datetime
from app.platforms.base import RawObservation


async def dump_json(url: str) -> RawObservation:
    from app.platforms.ytdlp import extract_info
    info = await extract_info(url)
    published_at = None
    if info.get("timestamp"):
        published_at = datetime.fromtimestamp(int(info["timestamp"]), tz=UTC).isoformat()
    return RawObservation(
        platform=(info.get("extractor_key") or "unknown").lower(),
        url=url,
        title=info.get("title"),
        caption=info.get("description") or info.get("title"),
        handle=info.get("uploader_id") or info.get("uploader"),
        thumbnail_url=info.get("thumbnail"),
        duration_seconds=int(info["duration"]) if info.get("duration") else None,
        published_at=published_at,
        payload={
            "source": "ytdlp",
            "uploader": info.get("uploader"),
            "view_count": info.get("view_count"),
            "like_count": info.get("like_count"),
            "webpage_url": info.get("webpage_url"),
        },
    )
```
(Not auto-wired into `platforms/tiktok.py`'s ladder this pass — opt-in.)

## Step 6 — Scheduled self-heal (arq cron + task + script)
- `app/workers/tasks/update_ytdlp.py`:
```python
async def update_ytdlp(ctx: dict) -> None:
    from app.platforms.ytdlp import ensure_latest
    await ensure_latest()
```
- Wire into `app/workers/main.py` `WorkerSettings`:
```python
from arq import cron
from app.workers.tasks.update_ytdlp import update_ytdlp
...
functions = [analyze_url, hydrate_candidate, score_candidates, update_ytdlp]
cron_jobs = [cron(update_ytdlp, hour=3, minute=0)]   # daily 03:00 UTC — pulls nightly
```
- `scripts/update_ytdlp.py`: `uv run python scripts/update_ytdlp.py` → `ensure_latest()`, prints old→new version.

## Step 7 — Terminal demo (`scripts/download_video.py`, new)
```python
#!/usr/bin/env python3
"""Download a real social-media video into object storage via yt-dlp.
    uv run python scripts/download_video.py <url>
    uv run python scripts/download_video.py <url> --info-only
"""
from __future__ import annotations
import argparse, asyncio, json, sys
from dataclasses import asdict
from app.infra.logging import bind_run, configure_logging
from app.platforms.ytdlp import YtdlpError, download_to_storage, extract_info
from uuid import uuid4


def main() -> int:
    configure_logging(); bind_run(uuid4().hex[:12])
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("url")
    p.add_argument("--info-only", action="store_true")
    a = p.parse_args()
    try:
        if a.info_only:
            info = asyncio.run(extract_info(a.url))
            keep = {k: info.get(k) for k in ("id","title","uploader_id","duration","view_count","like_count","ext","webpage_url")}
            print(json.dumps(keep, indent=2, ensure_ascii=False))
        else:
            print(json.dumps(asdict(asyncio.run(download_to_storage(a.url))), indent=2))
    except YtdlpError as exc:
        print(f"error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

## Step 8 — Logging (see Plan 05 for the framework)
This plan's modules emit these structured events (Plan 05 defines how they reach
the terminal + rotating files): `ytdlp.extract.start|ok|fail`,
`ytdlp.download.start|ok|fail`, `ytdlp.selfheal.triggered`, `ytdlp.update.ok|fail`.
Every `.fail` carries the URL and the yt-dlp stderr. The terminal script binds a
`run_id` so one download traces end-to-end. **Plan 05 must land first (or
together)** so `app.infra.logging.get_logger/configure_logging/bind_run` exist.

## Step 9 — Tests (`tests/test_adapters/test_ytdlp.py`, new)
- Unit (no network): `_base_argv()` includes `--impersonate chrome` + `--no-remote-components`, and `--cookies` only when configured (monkeypatch settings).
- Unit: `dump_json` mapping from a trimmed real TikTok `-J` fixture → title/handle/duration/published_at.
- Unit: `download_to_storage` raises `YtdlpDisabled` when `enable_ytdlp=False`.
- Network-tagged (deselected by default): real `download_to_storage` of a public TikTok URL against running MinIO → `size_bytes > 0`, object exists, first bytes are an MP4 `ftyp` box (not HTML); then clean up.

## Step 10 — Docs
- Flip this plan → 🟢 Done in `Docs/Plans/README.md`.
- Add `Docs/Completed/05-ytdlp-download.md` (plain language) + index row.

## Out of scope
- Instagram/Facebook cookie-file + ffmpeg-in-worker-image setup (wrapper already supports both via config).
- Wiring the yt-dlp metadata rung into `platforms/tiktok.py`.
- Proxy rotation for scale.
- Durable in-container auto-update (writable venv volume / scheduled image rebuild).
- DB/API wiring (bulk-download candidates → `media_assets`).

## Verification
1. `uv sync --extra scraping`; `ruff` + `mypy app/platforms app/scraping` clean.
2. `uv run pytest` (network deselected) green.
3. **The real demo (fixes the blocker):** with MinIO up,
   `uv run python scripts/download_video.py "https://www.tiktok.com/@rickastleyofficial/video/7593022588272561430"`
   → prints a `storage_key` + real `size_bytes`. Confirm the MinIO object's
   first bytes are an MP4 `ftyp` box, not a 504-byte "Access Denied" HTML page —
   the concrete proof the CDN block is solved.
4. `... --info-only` prints real title/uploader/duration/stats.
5. **Self-heal:** `uv run python scripts/update_ytdlp.py` prints the nightly version pulled.
