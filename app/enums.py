"""Every enum that appears in the schema or the API contract.

Kept as plain `str` enums (not Postgres native enums) so Alembic migrations
that add a new value are additive, not a type-alter. See §12 of the design doc.
"""

from __future__ import annotations

from enum import StrEnum


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ProviderState(StrEnum):
    """Nine states, because "it failed" is not useful information. See §5.5."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    EMPTY = "empty"  # the provider worked fine and found nothing — a real answer
    FAILED = "failed"
    RATE_LIMITED = "rate_limited"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class Classification(StrEnum):
    OFFICIAL = "official"
    POSSIBLE_OFFICIAL = "possible_official"
    REPOST = "repost"
    POSSIBLE_REPOST = "possible_repost"
    UNRELATED = "unrelated"
    UNKNOWN = "unknown"  # first-class answer: hydration was thin, we cannot compute


class ReviewStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class LeadStatus(StrEnum):
    NEW = "new"
    CONTACTED = "contacted"
    RESPONDED = "responded"
    WON = "won"
    LOST = "lost"
    ARCHIVED = "archived"


class TranscriptSource(StrEnum):
    YT_CAPTIONS = "yt_captions"
    YTDLP = "ytdlp"
    WHISPER = "whisper"
    NONE = "none"


class HydrationSource(StrEnum):
    OEMBED = "oembed"
    HTML_FETCH = "html_fetch"
    YTDLP = "ytdlp"
    MANUAL = "manual"
    NONE = "none"


class MediaStatus(StrEnum):
    AWAITING_UPLOAD = "awaiting_upload"
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    DELETED = "deleted"


class DraftTone(StrEnum):
    FRIENDLY = "friendly"
    FORMAL = "formal"
    BRIEF = "brief"


class Platform(StrEnum):
    YOUTUBE = "youtube"
    FACEBOOK = "facebook"
    INSTAGRAM = "instagram"
    TIKTOK = "tiktok"


class SerpBackend(StrEnum):
    SERPER = "serper"
    BRAVE = "brave"
    SEARXNG = "searxng"


class PipelineState(StrEnum):
    """Which stage a `candidate_videos` row has reached (Docs/Plans/09). The
    resume primitive: `candidates_in_state(run_id, DISCOVERED)` is exactly
    "what still owes hydration", independent of any in-memory list."""

    DISCOVERED = "discovered"
    HYDRATED = "hydrated"
    HYDRATE_FAILED = "hydrate_failed"
    DOWNLOADED = "downloaded"
    DOWNLOAD_FAILED = "download_failed"
    SCORED = "scored"
    SCORE_FAILED = "score_failed"


class EvidenceKind(StrEnum):
    TITLE_COS = "title_cos"
    DESCRIPTION_COS = "description_cos"
    HANDLE_JW = "handle_jw"
    HASHTAG_JACCARD = "hashtag_jaccard"
    SOUND_MATCH = "sound_match"
    ENTITY_OVERLAP = "entity_overlap"
    DURATION = "duration"
    RECENCY = "recency"
    THUMB_PHASH = "thumb_phash"
    VIDEOHASH = "videohash"
    VPDQ = "vpdq"
    TMK_PDQF = "tmk_pdqf"
    AUDIO_FP = "audio_fp"
    OCR_TEXT = "ocr_text"
    TRANSCRIPT = "transcript"
