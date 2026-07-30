"""The single wrapper around yt-dlp. See Docs/Plans/04-ytdlp-download.md.

yt-dlp runs as a SUBPROCESS (`python -m yt_dlp`), not in-process: each call is a
fresh Python process that imports whatever version is currently installed, so
update-on-failure self-heals immediately after a `pip -U`; it also sidesteps
yt-dlp being blocking/not-thread-safe and isolates a crashing/hung extractor
from our worker. All yt-dlp usage lives here (§3 blast radius, §9 ToS tier,
gated by ENABLE_YTDLP). Logging follows Docs/Plans/05-observability-logging.md's
event vocabulary: ytdlp.extract.*, ytdlp.download.*, ytdlp.selfheal.triggered,
ytdlp.update.*.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass

from app.config import settings
from app.infra.logging import get_logger
from app.scraping.download import upload_file_to_storage

log = get_logger(__name__)

# The self-heal (a full `uv pip install -U yt-dlp`) must happen AT MOST ONCE
# per process. Found live on a 305-candidate run: every failing candidate
# triggered its own update+retry, so one run fired 583 pip installs — slow,
# pointless (after the first, yt-dlp is already current), and hammering PyPI
# from N concurrent workers. The lock serializes the check; the flag makes
# every call after the first a no-op.
_selfheal_lock = asyncio.Lock()
_selfheal_done = False

# Failures a NEWER yt-dlp could plausibly fix — i.e. the extractor broke
# because TikTok changed its page shape. Everything else (IP blocked, video
# deleted/private, geo-restricted) is a property of the request, not the
# software, and updating cannot help.
_SELFHEAL_WORTHY = re.compile(
    r"unable to extract|unsupported url|extractor|no video formats|"
    r"failed to parse|please report this issue",
    re.IGNORECASE,
)


class YtdlpError(Exception):
    """Base class for every error this module raises."""


class YtdlpDisabled(YtdlpError):
    """Raised when `ENABLE_YTDLP=false` — the kill-switch is off."""


def _require_enabled() -> None:
    if not settings.enable_ytdlp:
        raise YtdlpDisabled("yt-dlp is disabled (ENABLE_YTDLP=false)")


def _base_argv() -> list[str]:
    argv = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--ignore-config",
        "--no-warnings",
        "--no-progress",
        "--no-playlist",
        "--no-remote-components",  # never fetch/run remote JS
        "--impersonate",
        settings.ytdlp_impersonate_target,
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
        raise YtdlpError(f"yt-dlp timed out after {timeout}s") from None
    return proc.returncode or 0, out, err


async def _run_with_selfheal(argv: list[str]) -> tuple[int, bytes, bytes]:
    """Run yt-dlp; on an EXTRACTOR failure, pip-update to the latest nightly
    ONCE PER PROCESS and retry (the fresh subprocess imports the new version).

    Two guards, both learned from a real 305-candidate run that fired 583 pip
    installs (see `_selfheal_done` / `_SELFHEAL_WORTHY` above):
      1. only extractor-shaped failures are worth an update at all, and
      2. only the first one in the process actually updates.
    """
    global _selfheal_done

    code, out, err = await _run(argv, settings.ytdlp_timeout_seconds)
    if code == 0 or not settings.ytdlp_auto_update:
        return code, out, err

    message = err.decode(errors="replace")
    if not _SELFHEAL_WORTHY.search(message):
        # e.g. "Your IP address is blocked" / deleted / private — a newer
        # yt-dlp cannot help, so don't pay for an update or a retry.
        log.info("ytdlp.selfheal.skipped", reason="not an extractor failure", exit_code=code)
        return code, out, err

    async with _selfheal_lock:
        if _selfheal_done:
            log.info("ytdlp.selfheal.skipped", reason="already updated this process")
            return code, out, err
        _selfheal_done = True
        log.warning("ytdlp.selfheal.triggered", exit_code=code)
        await ensure_latest()

    return await _run(argv, settings.ytdlp_timeout_seconds)


async def extract_info(url: str) -> dict:
    """Metadata only (`-J --skip-download`). Raises YtdlpError on failure."""
    _require_enabled()
    log.info("ytdlp.extract.start", url=url)
    code, out, err = await _run_with_selfheal([*_base_argv(), "-J", "--skip-download", url])
    if code != 0:
        msg = err.decode(errors="replace").strip() or f"exit {code}"
        log.error("ytdlp.extract.fail", url=url, error=msg)
        raise YtdlpError(msg)
    info = json.loads(out)
    log.info("ytdlp.extract.ok", url=url, video_id=info.get("id"), title=info.get("title"))
    return info


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class DownloadResult:
    storage_key: str
    size_bytes: int
    video_id: str
    ext: str
    content_sha256: str


async def download_to_storage(
    url: str, prefix: str = "tmp/ytdlp", fmt: str | None = None
) -> DownloadResult:
    """Download the real video file to a temp dir (yt-dlp handles CDN headers,
    impersonation, HLS/DASH+ffmpeg), then upload to `{prefix}/...` in MinIO,
    content-hashed into the object key. Size-capped via --max-filesize. Raises
    YtdlpError on failure.

    `prefix` fully determines the object path — it is NOT auto-namespaced
    under `tmp/`. Pass a `tmp/...` prefix for ephemeral, cleanup-eligible
    downloads (the default; see `media/retention.py`), or a durable prefix
    like `candidates/{job_id.hex}` for the persisted analysis corpus (see
    Docs/Plans/07-db-persistence-and-scoring.md) — those objects are tracked
    in `media_assets` and are NOT swept by the tmp/ retention cleanup.

    `fmt` overrides `settings.ytdlp_format` for this call. The default
    (`bv*+ba/b`) requires ffmpeg to mux separate video+audio streams, which is
    only installed on the media-worker image, not the lean api/worker image
    (see Dockerfile). Callers downloading from the lean image (e.g. the
    YouTube source-video leg of the pipeline) should pass a progressive-only
    format like `best[ext=mp4]/best` that needs no merge step."""
    _require_enabled()
    log.info("ytdlp.download.start", url=url)
    tmpdir = tempfile.mkdtemp(prefix="ytdlp-")
    try:
        argv = [
            *_base_argv(),
            "-f",
            fmt or settings.ytdlp_format,
            "--max-filesize",
            str(settings.media_max_upload_bytes),
            "-P",
            tmpdir,
            "-o",
            "%(id)s.%(ext)s",
            "--no-simulate",
            "--print",
            "after_move:filepath",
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
        stem, ext = os.path.splitext(name)
        sha = _sha256_file(filepath)
        key = f"{prefix}/{stem}-{sha[:8]}{ext}"
        await upload_file_to_storage(filepath, key)
        size = os.path.getsize(filepath)
        log.info(
            "ytdlp.download.ok", url=url, storage_key=key, size_bytes=size, sha256=sha[:12]
        )
        return DownloadResult(
            storage_key=key,
            size_bytes=size,
            video_id=stem,
            ext=ext.lstrip("."),
            content_sha256=sha,
        )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


async def ensure_latest() -> bool:
    """Best-effort pip-update yt-dlp to the latest NIGHTLY. Never raises.

    NOTE: in an immutable container this write is ephemeral (lost on restart)
    unless the venv sits on a writable volume; the durable container story is a
    scheduled image rebuild. On a VPS/dev venv it persists.

    Tries `uv pip install` first — this project is uv-managed, and uv-created
    venvs do NOT ship `pip` by default (confirmed: `python -m pip` fails here
    with "No module named pip"), so a plain `python -m pip install` silently
    fails everywhere this project actually runs. Falls back to `python -m pip`
    for environments where pip exists but `uv` doesn't (e.g. a traditional venv)."""
    uv_path = shutil.which("uv")
    if uv_path:
        argv = [uv_path, "pip", "install", "-U", "--pre", "yt-dlp[default]"]
    else:
        argv = [sys.executable, "-m", "pip", "install", "-U", "--pre", "yt-dlp[default]"]

    try:
        code, _out, err = await _run(argv, timeout=300)
    except YtdlpError as exc:
        log.error("ytdlp.update.fail", error=str(exc))
        return False
    if code == 0:
        log.info("ytdlp.update.ok", exit_code=code, tool="uv" if uv_path else "pip")
    else:
        log.error(
            "ytdlp.update.fail",
            exit_code=code,
            tool="uv" if uv_path else "pip",
            stderr=err.decode(errors="replace").strip()[-2000:],
        )
    return code == 0
