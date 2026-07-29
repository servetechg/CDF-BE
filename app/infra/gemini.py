"""The single wrapper around the Gemini API. See Docs/Plans/08.

REST via httpx rather than the `google-genai` SDK: we already depend on httpx,
the request is one POST with a JSON schema, and keeping the surface this small
means a Gemini outage is trivially contained.

**This module never raises.** Every failure path — no key, kill-switch off,
HTTP error, 429 quota, timeout, malformed JSON, unexpected response shape —
returns `None`. Callers MUST treat `None` as "use the deterministic fallback",
never as an error: Gemini is an enhancement to search-query quality, never a
dependency the pipeline can fail on.

Used for query generation ONLY. The scoring path is deliberately
LLM-free (owner decision) so matching stays fast, free and reproducible.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.config import settings
from app.infra.http import get_client
from app.infra.logging import get_logger

log = get_logger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def _redact(message: str) -> str:
    """Strip the API key out of an error string before it reaches a log.

    Not paranoia — found live: httpx puts the full request URL in its
    `HTTPStatusError` message, and the key travels as a `?key=` query param,
    so a plain `log.warning(error=str(exc))` writes the secret straight into
    `logs/cdf.log`. `_scrub_pii` can't catch this: it redacts field *names*,
    and here the secret is inside a value.
    """
    key = settings.gemini_api_key
    if key and key in message:
        message = message.replace(key, "***")
    # Belt and braces — also catch a key that arrived from somewhere else.
    return re.sub(r"([?&]key=)[^&\s\"']+", r"\1***", message)


async def generate_json(
    prompt: str,
    response_schema: dict[str, Any],
    *,
    temperature: float = 0.4,
    max_output_tokens: int = 1024,
) -> dict[str, Any] | None:
    """One structured-output Gemini call. Returns the parsed JSON object, or
    `None` on ANY failure.

    The API key is passed as a query param and is never logged — `infra/
    logging.py::_scrub_pii` also redacts `key`/`api_key`/`token` fields as a
    second line of defence.
    """
    if not settings.enable_llm_queries:
        log.info("llm.skipped", reason="ENABLE_LLM_QUERIES=false")
        return None
    if not settings.gemini_api_key:
        log.info("llm.skipped", reason="no GEMINI_API_KEY configured")
        return None

    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": response_schema,
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        },
    }
    url = GEMINI_URL.format(model=settings.gemini_model)
    log.info("llm.request.start", model=settings.gemini_model)

    try:
        resp = await get_client().post(
            url,
            json=body,
            params={"key": settings.gemini_api_key},
            timeout=settings.gemini_timeout_seconds,
        )
        if resp.status_code == 429:
            # Free-tier quota exhausted. A warning, not an error — the caller
            # falls back and the run continues normally.
            log.warning("llm.request.rate_limited", model=settings.gemini_model)
            return None
        if resp.status_code in (401, 403, 404):
            # MISCONFIGURATION, not a transient blip: a dead/renamed model, a
            # revoked key, or a key without access to this model. The run still
            # continues on the rule-based battery, but this must be LOUD —
            # found live: `gemini-2.5-flash-lite` was retired ("no longer
            # available to new users"), every call 404'd, and because every
            # failure logged identically at warning level the pipeline silently
            # ran rule-based-only for an unknown length of time. An operator
            # scanning logs needs to see this differently from a timeout.
            log.error(
                "llm.request.misconfigured",
                model=settings.gemini_model,
                status_code=resp.status_code,
                error=_redact(resp.text)[:300],
                hint="model retired/renamed, or key lacks access — check GEMINI_MODEL",
            )
            return None
        resp.raise_for_status()
        payload = resp.json()
        text = payload["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
    except Exception as exc:
        # Deliberately broad: an LLM enhancement must not be able to break a
        # run, whatever goes wrong (network, HTTP, JSON, response shape).
        log.warning("llm.request.fail", error=_redact(f"{type(exc).__name__}: {exc}")[:300])
        return None

    if not isinstance(parsed, dict):
        log.warning(
            "llm.request.fail", error=f"expected a JSON object, got {type(parsed).__name__}"
        )
        return None

    log.info("llm.request.ok", model=settings.gemini_model)
    return parsed
