"""Canonicalize + deduplicate candidate URLs coming back from search."""

from __future__ import annotations

from urllib.parse import urlparse, urlunparse


def canonicalize_url(url: str) -> str:
    """Strips tracking params, normalizes trailing slashes/scheme/casing.

    Deliberately does NOT strip the `www.` subdomain: some platforms' own
    endpoints reject the non-www form outright (e.g. TikTok's oEmbed returns
    a 400 without it) — a "canonical" URL that's no longer valid for its own
    downstream use isn't canonical, it's broken. Case-insensitive comparison
    already catches `WWW.`/`www.` variants without needing to remove it.
    """
    parsed = urlparse(url)
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"
    return urlunparse(("https", netloc, path, "", "", ""))


def dedupe(urls: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for url in urls:
        c = canonicalize_url(url)
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out
