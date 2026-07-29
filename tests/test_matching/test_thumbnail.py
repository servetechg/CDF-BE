"""Docs/Plans/07-db-persistence-and-scoring.md — thumbnail pHash. Generates
tiny in-memory images with PIL rather than depending on fixture files."""

from __future__ import annotations

from io import BytesIO

from app.matching.thumbnail import min_hamming_distance, phash
from PIL import Image


def _png_bytes(color: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", (64, 64), color=color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_phash_identical_image_is_identical_hash() -> None:
    data = _png_bytes((200, 30, 30))
    assert phash(data) == phash(data)


def test_min_hamming_distance_identical_hash_is_zero() -> None:
    h = phash(_png_bytes((10, 200, 10)))
    assert min_hamming_distance(h, {"maxresdefault": h}) == 0


def test_min_hamming_distance_takes_the_minimum_across_resolutions() -> None:
    candidate = phash(_png_bytes((10, 10, 200)))
    close = phash(_png_bytes((10, 10, 200)))
    far = phash(_png_bytes((250, 250, 250)))
    distance = min_hamming_distance(candidate, {"far": far, "close": close})
    assert distance == 0


def test_min_hamming_distance_no_source_hashes_is_max() -> None:
    candidate = phash(_png_bytes((10, 10, 200)))
    assert min_hamming_distance(candidate, {}) == 64
