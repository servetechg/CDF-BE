"""Docs/Plans/08 — the Gemini client, and specifically that it never leaks
the API key into logs.

The leak this guards against was real, not theoretical: httpx puts the full
request URL in its `HTTPStatusError` message, the key travels as a `?key=`
query param, and `_scrub_pii` can't help because it redacts field *names*
while the secret sits inside a value. Caught by a live 403 during Plan 08's
verification.
"""

from __future__ import annotations

import httpx
import pytest
import respx
from app.infra import gemini
from app.infra.gemini import _redact, generate_json

_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-lite:generateContent"
_SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
_KEY = "AIzaSyTESTKEY_do_not_use_1234567890"


@pytest.fixture(autouse=True)
def _configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gemini.settings, "enable_llm_queries", True)
    monkeypatch.setattr(gemini.settings, "gemini_api_key", _KEY)
    monkeypatch.setattr(gemini.settings, "gemini_model", "gemini-2.5-flash-lite")


def test_redact_removes_the_configured_key() -> None:
    message = f"HTTPStatusError: 403 for url 'https://x/v1beta/m:generateContent?key={_KEY}'"
    out = _redact(message)
    assert _KEY not in out
    assert "***" in out


def test_redact_removes_any_key_query_param() -> None:
    """Even a key that didn't come from settings must not survive."""
    out = _redact("failed: https://x/api?key=SOME_OTHER_SECRET&alt=json")
    assert "SOME_OTHER_SECRET" not in out


def test_redact_leaves_ordinary_messages_alone() -> None:
    assert _redact("ReadTimeout: too slow") == "ReadTimeout: too slow"


@respx.mock
async def test_http_error_does_not_leak_the_key_into_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The end-to-end guard: a real 403 (exactly what the live key returned)
    must not put the secret anywhere in the emitted log record."""
    respx.post(_URL).mock(return_value=httpx.Response(403, json={"error": "forbidden"}))

    with caplog.at_level("WARNING"):
        result = await generate_json("prompt", _SCHEMA)

    assert result is None  # fallback, never an exception
    assert _KEY not in caplog.text


@respx.mock
async def test_returns_parsed_object_on_success() -> None:
    respx.post(_URL).mock(
        return_value=httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}
        )
    )
    assert await generate_json("prompt", _SCHEMA) == {"ok": True}


@respx.mock
async def test_non_object_json_is_rejected() -> None:
    """A bare list/string is not a usable structured response."""
    respx.post(_URL).mock(
        return_value=httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "[1, 2, 3]"}]}}]}
        )
    )
    assert await generate_json("prompt", _SCHEMA) is None


async def test_disabled_short_circuits_without_a_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """respx is not active here — a real request would error."""
    monkeypatch.setattr(gemini.settings, "enable_llm_queries", False)
    assert await generate_json("prompt", _SCHEMA) is None


async def test_missing_key_short_circuits_without_a_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gemini.settings, "gemini_api_key", "")
    assert await generate_json("prompt", _SCHEMA) is None
