"""structlog + a PII-scrubbing processor. See §9 — public profile data is
still regulated under GDPR/CCPA, and logs are a common leak point.
"""

from __future__ import annotations

import structlog

_PII_KEYS = {"email", "phone", "api_key", "access_token", "password"}


def scrub_pii(logger: object, method_name: str, event_dict: dict) -> dict:
    for key in _PII_KEYS:
        if key in event_dict:
            event_dict[key] = "***"
    return event_dict


def configure_logging() -> None:
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            scrub_pii,
            structlog.processors.JSONRenderer(),
        ]
    )


def get_logger(*args, **kwargs):
    return structlog.get_logger(*args, **kwargs)
