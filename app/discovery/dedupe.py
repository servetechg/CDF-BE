"""Canonicalize + deduplicate candidate URLs coming back from search."""

from __future__ import annotations


def canonicalize_url(url: str) -> str:
    """Strips tracking params, normalizes trailing slashes/scheme/casing."""
    raise NotImplementedError


def dedupe(urls: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for url in urls:
        c = canonicalize_url(url)
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out
