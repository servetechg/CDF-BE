"""`PlatformAdapter` protocol + compliance tier. See §3 and §9.

Every legally-grey call to a social platform lives under `platforms/`, behind
an adapter that declares its compliance tier. Nothing outside `platforms/` and
`discovery/serp/` may open a socket to the outside world.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class ComplianceTier(StrEnum):
    LOW = "low"  # search-engine dorking, keyless/token-gated oEmbed
    MEDIUM = "medium"  # single-URL HTML fetch, yt-dlp metadata-only
    HIGH = "high"  # not built: Playwright + residential proxies


@dataclass
class RawObservation:
    """The shape every adapter returns, or it raises a typed error instead."""

    platform: str
    url: str
    title: str | None = None
    caption: str | None = None
    handle: str | None = None
    thumbnail_url: str | None = None
    duration_seconds: int | None = None
    published_at: str | None = None
    payload: dict | None = None


class PlatformAdapter(Protocol):
    compliance_tier: ComplianceTier

    async def hydrate(self, url: str) -> RawObservation: ...
