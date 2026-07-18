"""OCR frame-text matching — signal 9, media path only. See §6.

Compares PaddleOCR spans (`{text, bbox, t_start, t_end}`) from the candidate
against the source's on-screen text and the candidate's own caption. Catches
reposts that add subtitles, a watermark, or a channel logo.
"""

from __future__ import annotations


def compare_spans(source_spans: list[dict], candidate_spans: list[dict]) -> float:
    raise NotImplementedError
