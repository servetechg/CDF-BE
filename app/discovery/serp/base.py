"""The `SerpBackend` protocol every search backend implements."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class SerpResult:
    url: str
    title: str | None = None
    snippet: str | None = None


class QuotaError(Exception):
    """Backend is out of budget/credits for this window."""


class RateLimited(Exception):
    """Backend is temporarily throttling us."""


class TransientError(Exception):
    """Worth a backoff-and-retry; not a reason to mark the backend exhausted."""


class SerpBackend(Protocol):
    async def search(self, query: str, num: int = 10) -> list[SerpResult]: ...
