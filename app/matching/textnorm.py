"""Shared text normalization for matching. See Docs/Plans/08.

Every text comparison in `matching/` runs both sides through
`normalize_for_match()` first. Without it we were comparing a YouTube title
("Rick Astley - Never Gonna Give You Up (Official Video) (4K Remaster)")
against a TikTok caption ("Who would've thought? 🕺 #ricktok @friend") raw —
emoji, hashtags, mentions, URLs and platform boilerplate all counted as
signal. Measured `title_cos` on a genuine match was 0.085.

Pure and network-free (§3 rule 2) — no model, no I/O.
"""

from __future__ import annotations

import re
import unicodedata

# Platform boilerplate that carries no matching signal. Mirrors the twin list
# in `discovery/source_signals.py` (used there for query building).
_BOILERPLATE_RE = re.compile(
    r"\b(official\s+(music\s+)?video|official\s+audio|official\s+trailer"
    r"|lyric(s)?(\s+video)?|4k|8k|hd|uhd|hq|remaster(ed)?|full\s+video"
    r"|music\s+video|mv|visualizer|audio\s+only|clip\s+officiel)\b",
    re.IGNORECASE,
)

_URL_RE = re.compile(r"https?://\S+|www\.\S+")
_MENTION_RE = re.compile(r"@[\w.]+")
_HASHTAG_RE = re.compile(r"#(\w+)")
# Keep letters/digits/spaces/apostrophes; everything else (emoji, punctuation,
# separators like "|" and "-") becomes a space.
_NON_TEXT_RE = re.compile(r"[^\w\s']", re.UNICODE)

_PROPER_RE = re.compile(r"\b(?:[A-Z][\w']*(?:\s+[A-Z][\w']*)*)\b")
_NUMERIC_RE = re.compile("\\b\\d+(?:[-\\u2013]\\d+)?\\b")

# Tokens too generic to identify a specific video.
_ENTITY_STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "in", "on", "at", "for", "to", "my",
    "official", "video", "new", "live", "full", "best", "top", "watch", "this",
    "i", "we", "you", "it", "is", "was", "with",
}


def _strip_emoji(text: str) -> str:
    """Drop symbol/pictograph codepoints, keeping letters, digits and marks.
    Unicode-category based rather than a hand-maintained emoji range list."""
    return "".join(ch for ch in text if unicodedata.category(ch) not in {"So", "Sk", "Cs", "Cf"})


def normalize_for_match(text: str | None) -> str:
    """Lowercased, whitespace-collapsed text with emoji, URLs, @mentions,
    #hashtags and platform boilerplate removed.

    `"Rick Astley - Never Gonna Give You Up (Official Video) (4K Remaster)"`
    -> `"rick astley never gonna give you up"`
    """
    if not text:
        return ""
    cleaned = _URL_RE.sub(" ", text)
    cleaned = _MENTION_RE.sub(" ", cleaned)
    cleaned = _HASHTAG_RE.sub(" ", cleaned)
    cleaned = _strip_emoji(cleaned)
    cleaned = _BOILERPLATE_RE.sub(" ", cleaned)
    cleaned = _NON_TEXT_RE.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def extract_hashtags(text: str | None) -> set[str]:
    """The `#tags` in a caption/description, lowercased, without the `#`."""
    return {h.lower() for h in _HASHTAG_RE.findall(text or "")}


def extract_entities(text: str | None) -> set[str]:
    """Cheap proper-noun extraction: capitalised words/runs plus numeric and
    scoreline tokens ("Ronaldo", "Portugal", "2-1", "2026"). No NLP model.

    Hashtag bodies count as entities too — a repost's `#Ronaldo` is exactly
    the identifying token we want, even though `normalize_for_match` strips
    the hashtag markup for prose comparison.
    """
    if not text:
        return set()
    entities: set[str] = set()

    for tag in _HASHTAG_RE.findall(text):
        token = tag.lower()
        if len(token) > 2 and token not in _ENTITY_STOPWORDS:
            entities.add(token)

    # Run proper-noun detection on text that still has its capitalisation but
    # no emoji/URL/mention noise.
    prose = _MENTION_RE.sub(" ", _URL_RE.sub(" ", text))
    prose = _strip_emoji(prose)
    prose = _HASHTAG_RE.sub(" ", prose)

    for match in _PROPER_RE.findall(prose):
        if _BOILERPLATE_RE.fullmatch(match.strip()):
            continue
        for word in match.split():
            token = re.sub(r"[^\w']", "", word).lower()
            if len(token) > 2 and token not in _ENTITY_STOPWORDS:
                entities.add(token)

    for num in _NUMERIC_RE.findall(prose):
        if len(num) >= 2:
            entities.add(num)

    return entities
