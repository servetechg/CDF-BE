"""PaddleOCR on sampled frames. See §8, step 7.

PP-OCRv4 mobile — ~17 MB, 80+ languages, millisecond CPU inference. Chosen
over Tesseract because social video text is stylized, multilingual, and
heavily compressed.
"""

from __future__ import annotations


async def ocr_frames(frame_paths: list[str]) -> list[dict]:
    """Returns `[{text, bbox, t_start, t_end}, ...]`."""
    raise NotImplementedError
