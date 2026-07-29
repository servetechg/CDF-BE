"""Docs/Plans/08 — Gemini query generation and, critically, EVERY fallback
path. Fully respx-mocked: no real Gemini call, so this runs in the default
(no-network) suite.

The fallback tests matter more than the happy path. Gemini is an enhancement
to query quality and must never be load-bearing — any failure has to degrade
silently to the rule-based builder.
"""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from app.discovery import llm_queries
from app.discovery.llm_queries import _sanitize, generate_queries
from app.discovery.query_builder import BuiltQuery

_INFO = {
    "id": "dQw4w9WgXcQ",
    "title": "Cristiano Ronaldo Goal | Portugal 2-1 Croatia",
    "uploader": "FIFA",
    "description": "Ronaldo scores a stunning free kick.",
    "tags": ["world cup", "ronaldo"],
    "duration": 120,
}

_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-lite:generateContent"


def _gemini_response(queries: list[dict[str, str]]) -> httpx.Response:
    """The real Gemini shape: JSON-as-a-string inside candidates[0]."""
    return httpx.Response(
        200,
        json={
            "candidates": [
                {"content": {"parts": [{"text": json.dumps({"queries": queries})}]}}
            ]
        },
    )


@pytest.fixture(autouse=True)
def _enabled_with_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Most tests need the feature on and a key present; the tests that check
    the disabled/unkeyed paths override this explicitly."""
    monkeypatch.setattr(llm_queries.settings, "enable_llm_queries", True)
    monkeypatch.setattr(llm_queries.settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(llm_queries.settings, "gemini_model", "gemini-2.5-flash-lite")
    monkeypatch.setattr(llm_queries.settings, "llm_queries_per_platform", 5)


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bypass Redis entirely — these tests are about the Gemini path."""

    async def _miss(key: str) -> None:
        return None

    async def _noop(key: str, value: dict, ttl_seconds: int = 0) -> None:
        return None

    monkeypatch.setattr(llm_queries.cache, "get_json", _miss)
    monkeypatch.setattr(llm_queries.cache, "set_json", _noop)


# --- happy path -----------------------------------------------------------


@respx.mock
async def test_happy_path_returns_site_wrapped_built_queries() -> None:
    respx.post(_GEMINI_URL).mock(
        return_value=_gemini_response(
            [
                {"query": "ronaldo portugal croatia goal", "rationale": "entities"},
                {"query": "ronaldo world cup 2026", "rationale": "event"},
            ]
        )
    )

    out = await generate_queries(_INFO, "tiktok")

    assert out is not None
    assert len(out) == 2
    assert all(isinstance(q, BuiltQuery) for q in out)
    assert all(q.source == "llm" for q in out)
    # site: scoping is OURS, not the model's
    assert out[0].text == "(site:tiktok.com) ronaldo portugal croatia goal"
    assert out[0].rank == 1
    assert out[1].rank == 2


@respx.mock
async def test_respects_the_per_platform_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_queries.settings, "llm_queries_per_platform", 2)
    respx.post(_GEMINI_URL).mock(
        return_value=_gemini_response(
            [{"query": f"query number {i}", "rationale": "x"} for i in range(6)]
        )
    )

    out = await generate_queries(_INFO, "tiktok")

    assert out is not None
    assert len(out) == 2


@respx.mock
async def test_model_supplied_operators_are_sanitized_away() -> None:
    """The model is told not to emit operators; it sometimes does anyway."""
    respx.post(_GEMINI_URL).mock(
        return_value=_gemini_response(
            [{"query": 'site:tiktok.com "ronaldo goal" OR portugal', "rationale": "x"}]
        )
    )

    out = await generate_queries(_INFO, "tiktok")

    assert out is not None
    assert out[0].text == "(site:tiktok.com) ronaldo goal portugal"
    assert out[0].text.count("site:") == 1  # ours only
    assert '"' not in out[0].text


@respx.mock
async def test_duplicate_queries_are_deduped() -> None:
    respx.post(_GEMINI_URL).mock(
        return_value=_gemini_response(
            [
                {"query": "ronaldo goal", "rationale": "a"},
                {"query": "Ronaldo Goal", "rationale": "b"},  # same after normalization
                {"query": "portugal croatia", "rationale": "c"},
            ]
        )
    )

    out = await generate_queries(_INFO, "tiktok")

    assert out is not None
    assert len(out) == 2


# --- fallback paths (the important ones) ----------------------------------


async def test_fallback_when_feature_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_queries.settings, "enable_llm_queries", False)
    assert await generate_queries(_INFO, "tiktok") is None


async def test_fallback_when_no_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_queries.settings, "gemini_api_key", "")
    assert await generate_queries(_INFO, "tiktok") is None


@respx.mock
async def test_fallback_on_http_500() -> None:
    respx.post(_GEMINI_URL).mock(return_value=httpx.Response(500, json={"error": "boom"}))
    assert await generate_queries(_INFO, "tiktok") is None


@respx.mock
async def test_fallback_on_rate_limit_429() -> None:
    """Free-tier quota exhausted — a warning, never an exception."""
    respx.post(_GEMINI_URL).mock(return_value=httpx.Response(429, json={"error": "quota"}))
    assert await generate_queries(_INFO, "tiktok") is None


@respx.mock
async def test_fallback_on_timeout() -> None:
    respx.post(_GEMINI_URL).mock(side_effect=httpx.ReadTimeout("too slow"))
    assert await generate_queries(_INFO, "tiktok") is None


@respx.mock
async def test_fallback_on_malformed_json_from_model() -> None:
    respx.post(_GEMINI_URL).mock(
        return_value=httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "not json at all"}]}}]}
        )
    )
    assert await generate_queries(_INFO, "tiktok") is None


@respx.mock
async def test_fallback_on_unexpected_response_shape() -> None:
    respx.post(_GEMINI_URL).mock(return_value=httpx.Response(200, json={"nope": True}))
    assert await generate_queries(_INFO, "tiktok") is None


@respx.mock
async def test_fallback_when_every_query_sanitizes_to_empty() -> None:
    respx.post(_GEMINI_URL).mock(
        return_value=_gemini_response([{"query": 'site:tiktok.com ""', "rationale": "x"}])
    )
    assert await generate_queries(_INFO, "tiktok") is None


async def test_fallback_on_unknown_platform() -> None:
    assert await generate_queries(_INFO, "myspace") is None


# --- cache ----------------------------------------------------------------


async def test_cache_hit_returns_without_calling_gemini(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Quota safety: a re-run of the same video must not hit the API. respx
    is NOT active here, so any real request would error out."""

    async def _hit(key: str) -> dict:
        return {"queries": [{"text": "(site:tiktok.com) cached", "rank": 1, "source": "llm"}]}

    monkeypatch.setattr(llm_queries.cache, "get_json", _hit)

    out = await generate_queries(_INFO, "tiktok")

    assert out is not None
    assert out[0].text == "(site:tiktok.com) cached"


async def test_corrupt_cache_entry_is_treated_as_a_miss(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cache written by an older code shape must not crash the pipeline."""

    async def _corrupt(key: str) -> dict:
        return {"queries": [{"unexpected_field": "old shape"}]}

    monkeypatch.setattr(llm_queries.cache, "get_json", _corrupt)

    with respx.mock:
        respx.post(_GEMINI_URL).mock(
            return_value=_gemini_response([{"query": "fresh query", "rationale": "x"}])
        )
        out = await generate_queries(_INFO, "tiktok")

    assert out is not None
    assert out[0].text == "(site:tiktok.com) fresh query"


# --- sanitizer ------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('site:tiktok.com ronaldo', "ronaldo"),
        ('"exact phrase"', "exact phrase"),
        ("ronaldo OR messi", "ronaldo messi"),
        ("#Ronaldo #WorldCup", "Ronaldo WorldCup"),
        ("inurl:video ronaldo", "ronaldo"),
        ("  spaced   out  ", "spaced out"),
        ("", ""),
    ],
)
def test_sanitize(raw: str, expected: str) -> None:
    assert _sanitize(raw) == expected
