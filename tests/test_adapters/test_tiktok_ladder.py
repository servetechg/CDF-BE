"""Docs/Plans/06-tiktok-download-and-ranking.md — yt-dlp is the primary rung
in the TikTok hydration ladder; scraper and oEmbed fill in what's missing."""

from __future__ import annotations

import pytest
from app.enums import HydrationSource
from app.platforms import tiktok
from app.platforms.base import RawObservation
from app.platforms.ytdlp import YtdlpDisabled, YtdlpError

URL = "https://www.tiktok.com/@marcusbuilds/video/123"


def _ytdlp_obs() -> RawObservation:
    return RawObservation(
        platform="tiktok",
        url=URL,
        title="a cabin in the woods",
        caption="a cabin in the woods #build",
        handle="marcusbuilds",
        thumbnail_url="https://cdn/ytdlp-thumb.jpg",
        duration_seconds=42,
        published_at="2023-11-14T00:00:00+00:00",
        payload={"uploader": "Marcus Builds", "view_count": 1000, "like_count": 50},
    )


def _scraped_obs() -> RawObservation:
    return RawObservation(
        platform="tiktok",
        url=URL,
        title=None,
        caption="scraped caption",
        handle="marcusbuilds",
        thumbnail_url="https://cdn/scraped-thumb.jpg",
        duration_seconds=None,
        published_at=None,
        payload={"source": "scraper_http", "video_url": "https://cdn/play.mp4", "stats": {}},
    )


def _oembed_obs() -> RawObservation:
    return RawObservation(
        platform="tiktok",
        url=URL,
        title="oembed title",
        caption="oembed title",
        handle="marcusbuilds",
        thumbnail_url="https://cdn/oembed-thumb.jpg",
        duration_seconds=None,
        published_at=None,
        payload={"source": "oembed", "raw": {}},
    )


async def test_hydrate_prefers_ytdlp_fields_and_skips_scraper_when_complete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A complete yt-dlp observation short-circuits the scraper entirely
    (Docs/Plans/09). The scraper's one unique field (`video_url`) is
    deliberately given up here: at 300+ candidates its blocked-HTTP fallback
    spawns a headless browser per candidate, which dominated the whole
    hydrate stage on a real run."""
    scraper_calls = 0

    async def fake_ytdlp_dump(url: str) -> RawObservation:
        return _ytdlp_obs()

    async def fake_oembed(url: str) -> RawObservation:
        return _oembed_obs()

    async def fake_fetch_and_parse(url: str, platform: str) -> RawObservation:
        nonlocal scraper_calls
        scraper_calls += 1
        return _scraped_obs()

    monkeypatch.setattr(tiktok, "ytdlp_dump", fake_ytdlp_dump)
    monkeypatch.setattr(tiktok, "tiktok_oembed", fake_oembed)
    monkeypatch.setattr(tiktok, "fetch_and_parse", fake_fetch_and_parse)

    result = await tiktok.hydrate(URL)

    assert scraper_calls == 0  # the expensive rung never ran
    assert result.title == "a cabin in the woods"  # yt-dlp's, not oEmbed's
    assert result.duration_seconds == 42  # only yt-dlp has this
    assert result.payload is not None
    assert result.payload["hydration_source"] == HydrationSource.YTDLP.value
    assert result.payload["view_count"] == 1000  # yt-dlp field survives


async def test_hydrate_still_runs_scraper_when_ytdlp_is_incomplete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The skip is conditional, not unconditional — a yt-dlp result missing
    stats/duration still gets enriched by the scraper, and its fields survive
    the merge."""
    thin_ytdlp = RawObservation(
        platform="tiktok", url=URL, title="a cabin in the woods", caption=None,
        handle="marcusbuilds", thumbnail_url=None,
        duration_seconds=None,  # gap -> scraper must run
        published_at=None, payload={"uploader": "Marcus Builds"},
    )

    async def fake_ytdlp_dump(url: str) -> RawObservation:
        return thin_ytdlp

    async def fake_oembed(url: str) -> RawObservation:
        return _oembed_obs()

    async def fake_fetch_and_parse(url: str, platform: str) -> RawObservation:
        return _scraped_obs()

    monkeypatch.setattr(tiktok, "ytdlp_dump", fake_ytdlp_dump)
    monkeypatch.setattr(tiktok, "tiktok_oembed", fake_oembed)
    monkeypatch.setattr(tiktok, "fetch_and_parse", fake_fetch_and_parse)

    result = await tiktok.hydrate(URL)

    assert result.payload is not None
    assert result.payload["video_url"] == "https://cdn/play.mp4"  # scraper field survives


async def test_hydrate_falls_back_to_scraper_then_oembed_when_ytdlp_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_ytdlp_dump(url: str) -> RawObservation:
        raise YtdlpDisabled("yt-dlp is disabled (ENABLE_YTDLP=false)")

    async def fake_oembed(url: str) -> RawObservation:
        return _oembed_obs()

    async def fake_fetch_and_parse(url: str, platform: str) -> RawObservation:
        return _scraped_obs()

    monkeypatch.setattr(tiktok, "ytdlp_dump", fake_ytdlp_dump)
    monkeypatch.setattr(tiktok, "tiktok_oembed", fake_oembed)
    monkeypatch.setattr(tiktok, "fetch_and_parse", fake_fetch_and_parse)

    result = await tiktok.hydrate(URL)

    assert result.payload is not None
    assert result.payload["hydration_source"] == HydrationSource.HTML_FETCH.value
    assert result.caption == "scraped caption"


async def test_hydrate_is_thin_when_all_three_sources_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_ytdlp_dump(url: str) -> RawObservation:
        raise YtdlpError("no formats")

    async def fake_oembed(url: str) -> RawObservation | None:
        return None

    async def fake_fetch_and_parse(url: str, platform: str) -> RawObservation | None:
        return None

    monkeypatch.setattr(tiktok, "ytdlp_dump", fake_ytdlp_dump)
    monkeypatch.setattr(tiktok, "tiktok_oembed", fake_oembed)
    monkeypatch.setattr(tiktok, "fetch_and_parse", fake_fetch_and_parse)

    result = await tiktok.hydrate(URL)

    assert result.payload is not None
    assert result.payload["hydration_source"] == HydrationSource.NONE.value
    assert result.payload["evidence_hints"] == "thin"


async def test_quick_look_extracts_handle_caption_and_sound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_oembed(url: str) -> RawObservation:
        return RawObservation(
            platform="tiktok",
            url=url,
            title="We have loved every second of this tour",
            caption="We have loved every second of this tour",
            handle="rickastleyofficial",
            thumbnail_url=None,
            payload={
                "source": "oembed",
                "raw": {
                    "author_name": "Rick Astley",
                    "html": (
                        '<a title="♬ Never Gonna Give You Up - Rick Astley" '
                        'href="https://www.tiktok.com/music/x">'
                        "♬ Never Gonna Give You Up - Rick Astley</a>"
                    ),
                },
            },
        )

    monkeypatch.setattr(tiktok, "tiktok_oembed", fake_oembed)

    look = await tiktok.quick_look(URL)
    assert look["handle"] == "rickastleyofficial"
    assert look["author_name"] == "Rick Astley"
    assert look["sound"] == "Never Gonna Give You Up - Rick Astley"


async def test_quick_look_returns_empty_dict_on_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_oembed(url: str) -> RawObservation | None:
        return None

    monkeypatch.setattr(tiktok, "tiktok_oembed", fake_oembed)

    assert await tiktok.quick_look(URL) == {}
