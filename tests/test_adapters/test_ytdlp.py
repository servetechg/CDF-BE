"""Contract tests for the yt-dlp wrapper. See Docs/Plans/04-ytdlp-download.md."""

from __future__ import annotations

import pytest
from app.platforms import ytdlp
from app.platforms.hydration.ytdlp import dump_json

# --- trimmed but realistically-shaped `yt-dlp -J` info dict for a TikTok URL ---
# `uploader`/`uploader_id` values match real yt-dlp TikTok output (verified
# live, Docs/Plans/07-db-persistence-and-scoring.md): `uploader` is the
# readable @handle-slug, `uploader_id` is TikTok's opaque numeric account id
# — the OPPOSITE of what those field names suggest, and the opposite of
# YouTube's mapping for the same two fields.
_INFO = {
    "id": "7593022588272561430",
    "title": "how many frogs did you find?",
    "description": "how many frogs did you find? #Minecraft",
    "uploader": "tiktok",
    "uploader_id": "107955",
    "duration": 42.5,
    "timestamp": 1700000000,
    "thumbnail": "https://p16-sign.tiktokcdn.com/thumb.jpg",
    "view_count": 1000,
    "like_count": 50,
    "webpage_url": "https://www.tiktok.com/@tiktok/video/7593022588272561430",
    "extractor_key": "TikTok",
}


def test_base_argv_includes_impersonate_and_no_remote_components(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ytdlp.settings, "ytdlp_impersonate_target", "chrome")
    monkeypatch.setattr(ytdlp.settings, "ytdlp_cookiefile", "")
    monkeypatch.setattr(ytdlp.settings, "ffmpeg_location", "")

    argv = ytdlp._base_argv()

    assert "--impersonate" in argv
    assert argv[argv.index("--impersonate") + 1] == "chrome"
    assert "--no-remote-components" in argv
    assert "--cookies" not in argv
    assert "--ffmpeg-location" not in argv


def test_base_argv_includes_cookies_only_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ytdlp.settings, "ytdlp_cookiefile", "/tmp/cookies.txt")

    argv = ytdlp._base_argv()

    assert "--cookies" in argv
    assert argv[argv.index("--cookies") + 1] == "/tmp/cookies.txt"


def test_base_argv_includes_ffmpeg_location_only_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ytdlp.settings, "ffmpeg_location", "/usr/bin/ffmpeg")

    argv = ytdlp._base_argv()

    assert "--ffmpeg-location" in argv
    assert argv[argv.index("--ffmpeg-location") + 1] == "/usr/bin/ffmpeg"


async def test_download_to_storage_raises_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ytdlp.settings, "enable_ytdlp", False)

    with pytest.raises(ytdlp.YtdlpDisabled):
        await ytdlp.download_to_storage("https://www.tiktok.com/@u/video/1")


async def test_extract_info_raises_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ytdlp.settings, "enable_ytdlp", False)

    with pytest.raises(ytdlp.YtdlpDisabled):
        await ytdlp.extract_info("https://www.tiktok.com/@u/video/1")


async def test_dump_json_maps_info_dict_to_raw_observation(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fake_extract_info(url: str) -> dict:
        return _INFO

    monkeypatch.setattr(ytdlp, "extract_info", _fake_extract_info)

    obs = await dump_json("https://www.tiktok.com/@tiktok/video/7593022588272561430")

    assert obs.platform == "tiktok"
    assert obs.title == "how many frogs did you find?"
    assert obs.handle == "tiktok"
    assert obs.duration_seconds == 42
    assert obs.published_at == "2023-11-14T22:13:20+00:00"
    assert obs.payload is not None
    assert obs.payload["view_count"] == 1000


async def test_dump_json_prefers_uploader_over_uploader_id_for_tiktok(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression test: TikTok's `uploader_id` is an opaque numeric account
    id, not a handle — using it broke every handle-based comparison
    downstream without ever raising an error (found live)."""

    async def _fake_extract_info(url: str) -> dict:
        return {**_INFO, "uploader": "rickastleyofficial", "uploader_id": "6747248159023481862"}

    monkeypatch.setattr(ytdlp, "extract_info", _fake_extract_info)

    obs = await dump_json("https://www.tiktok.com/@rickastleyofficial/video/1")
    assert obs.handle == "rickastleyofficial"


async def test_dump_json_prefers_uploader_id_over_uploader_for_youtube(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The opposite mapping on YouTube: `uploader_id` is the @handle,
    `uploader` is the display name."""

    async def _fake_extract_info(url: str) -> dict:
        return {
            **_INFO,
            "extractor_key": "Youtube",
            "uploader": "Rick Astley",
            "uploader_id": "@RickAstleyYT",
        }

    monkeypatch.setattr(ytdlp, "extract_info", _fake_extract_info)

    obs = await dump_json("https://www.youtube.com/watch?v=1")
    assert obs.handle == "@RickAstleyYT"


async def test_dump_json_handles_missing_timestamp(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fake_extract_info(url: str) -> dict:
        return {**_INFO, "timestamp": None}

    monkeypatch.setattr(ytdlp, "extract_info", _fake_extract_info)

    obs = await dump_json("https://www.tiktok.com/@tiktok/video/7593022588272561430")

    assert obs.published_at is None


@pytest.mark.network
async def test_download_to_storage_real_tiktok_video() -> None:
    """Requires a running MinIO (docker compose up -d minio) and real network."""
    from app.config import settings
    from app.scraping.download import _s3_client

    url = "https://www.tiktok.com/@rickastleyofficial/video/7593022588272561430"
    result = await ytdlp.download_to_storage(url, prefix="test-ytdlp")

    assert result.size_bytes > 0
    client = _s3_client()
    try:
        head = client.head_object(Bucket=settings.object_storage_bucket, Key=result.storage_key)
        assert head["ContentLength"] == result.size_bytes
    finally:
        client.delete_object(Bucket=settings.object_storage_bucket, Key=result.storage_key)


# --------------------------------------------------------------------------
# Self-heal guards (Docs/Plans/09 follow-up). Found live: a 305-candidate run
# fired 583 `uv pip install -U yt-dlp` subprocesses, because EVERY failing
# candidate triggered its own update+retry.
# --------------------------------------------------------------------------


@pytest.fixture
def _reset_selfheal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ytdlp, "_selfheal_done", False)


async def test_selfheal_updates_only_once_per_process(
    monkeypatch: pytest.MonkeyPatch, _reset_selfheal: None
) -> None:
    updates = 0

    async def fake_ensure_latest() -> bool:
        nonlocal updates
        updates += 1
        return True

    async def always_extractor_failure(argv: list[str], timeout: float | None = None):
        return 1, b"", b"ERROR: Unable to extract universal data for rehydration"

    monkeypatch.setattr(ytdlp, "ensure_latest", fake_ensure_latest)
    monkeypatch.setattr(ytdlp, "_run", always_extractor_failure)

    for _ in range(5):
        await ytdlp._run_with_selfheal(["x"])

    assert updates == 1, "the pip update must fire at most once per process"


async def test_selfheal_skips_failures_an_update_cannot_fix(
    monkeypatch: pytest.MonkeyPatch, _reset_selfheal: None
) -> None:
    """An IP block / deleted video is a property of the request, not of the
    installed yt-dlp version — updating and retrying just wastes time."""
    updates = 0

    async def fake_ensure_latest() -> bool:
        nonlocal updates
        updates += 1
        return True

    async def ip_blocked(argv: list[str], timeout: float | None = None):
        return 1, b"", b"ERROR: Your IP address is blocked from accessing this post"

    monkeypatch.setattr(ytdlp, "ensure_latest", fake_ensure_latest)
    monkeypatch.setattr(ytdlp, "_run", ip_blocked)

    for _ in range(3):
        await ytdlp._run_with_selfheal(["x"])

    assert updates == 0
