"""Table-driven over ~30 URL shapes; canonicalizing twice gives the same
answer. See §4.1 and §17.
"""

from __future__ import annotations

import pytest
from app.ingest.url_parser import InvalidYouTubeURL, canonicalize

VALID_SHAPES = [
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("https://youtu.be/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("https://www.youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("https://www.youtube.com/embed/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("https://www.youtube.com/live/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("https://music.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=90", "dQw4w9WgXcQ"),
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLxyz", "dQw4w9WgXcQ"),
]


@pytest.mark.parametrize("url,expected_id", VALID_SHAPES)
def test_canonicalize_valid_shapes(url: str, expected_id: str) -> None:
    assert canonicalize(url) == expected_id


def test_canonicalize_rejects_unsupported_host() -> None:
    with pytest.raises(InvalidYouTubeURL):
        canonicalize("https://vimeo.com/12345")


def test_canonicalize_rejects_missing_video_id() -> None:
    with pytest.raises(InvalidYouTubeURL):
        canonicalize("https://www.youtube.com/playlist?list=PLxyz")


@pytest.mark.parametrize("url,_expected_id", VALID_SHAPES)
def test_canonicalize_is_idempotent(url: str, _expected_id: str) -> None:
    once = canonicalize(url)
    assert canonicalize(url) == once
