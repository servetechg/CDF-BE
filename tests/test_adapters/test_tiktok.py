"""Contract tests for the TikTok adapter. See Docs/Plans/02-tiktok-hydration.md."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from app.enums import Platform
from app.platforms.detect import detect_platform
from app.platforms.hydration.html_fetch import _parse_universal_data
from app.platforms.hydration.oembed import tiktok_oembed

# --- trimmed but realistically-shaped __UNIVERSAL_DATA_FOR_REHYDRATION__ ---
_UNIVERSAL = json.dumps(
    {
        "__DEFAULT_SCOPE__": {
            "webapp.video-detail": {
                "itemInfo": {
                    "itemStruct": {
                        "id": "123",
                        "desc": "a cabin in the woods #build",
                        "createTime": "1700000000",
                        "author": {"uniqueId": "marcusbuilds", "nickname": "Marcus Builds"},
                        "video": {
                            "duration": 42,
                            "cover": "https://cdn/cover.jpg",
                            "playAddr": "https://cdn/play.mp4",
                        },
                        "stats": {
                            "playCount": 1000,
                            "diggCount": 50,
                            "commentCount": 3,
                            "shareCount": 7,
                        },
                    }
                }
            }
        }
    }
)

_OEMBED = {
    "title": "a cabin in the woods",
    "author_name": "Marcus Builds",
    "author_url": "https://www.tiktok.com/@marcusbuilds",
    "thumbnail_url": "https://cdn/thumb.jpg",
}


def test_detect_platform_tiktok() -> None:
    assert detect_platform("https://www.tiktok.com/@u/video/123") is Platform.TIKTOK


def test_parse_universal_data_maps_core_fields() -> None:
    parsed = _parse_universal_data(_UNIVERSAL)
    assert parsed["caption"] == "a cabin in the woods #build"
    assert parsed["handle"] == "marcusbuilds"
    assert parsed["duration_seconds"] == 42
    assert parsed["video_url"] == "https://cdn/play.mp4"
    assert parsed["stats"]["play_count"] == 1000


def test_parse_universal_data_handles_garbage() -> None:
    assert _parse_universal_data(None) == {}
    assert _parse_universal_data("<html>blocked</html>") == {}


@respx.mock
async def test_tiktok_oembed_maps_fields() -> None:
    respx.get("https://www.tiktok.com/oembed").mock(
        return_value=httpx.Response(200, json=_OEMBED)
    )
    obs = await tiktok_oembed("https://www.tiktok.com/@marcusbuilds/video/123")
    assert obs is not None
    assert obs.title == "a cabin in the woods"
    assert obs.handle == "marcusbuilds"
    assert obs.thumbnail_url == "https://cdn/thumb.jpg"


@respx.mock
async def test_tiktok_oembed_returns_none_on_error_body() -> None:
    respx.get("https://www.tiktok.com/oembed").mock(return_value=httpx.Response(200, json={}))
    assert await tiktok_oembed("https://www.tiktok.com/@u/video/1") is None


@pytest.mark.network
async def test_hydrate_real_tiktok_url() -> None:
    """Real network — deselected by default. Asserts we get *some* baseline."""
    from app.platforms import tiktok

    url = "https://www.tiktok.com/@tiktok/video/7106594312292453675"  # replace w/ a live URL
    obs = await tiktok.hydrate(url)
    assert obs.payload is not None
    assert obs.payload.get("evidence_hints") != "thin"  # oEmbed alone should carry it
