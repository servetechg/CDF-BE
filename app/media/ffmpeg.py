"""ffprobe, keyframes, PCM WAV, thumbnails. See §8, steps 2-3."""

from __future__ import annotations


async def probe(video_path: str) -> dict:
    """ffprobe -> container, codec, duration, resolution."""
    raise NotImplementedError


async def extract_keyframes(video_path: str, out_dir: str, fps: int = 1) -> list[str]:
    """`ffmpeg -vf fps=1` -> one keyframe per second."""
    raise NotImplementedError


async def extract_pcm_wav(video_path: str, out_path: str) -> str:
    """`ffmpeg -ac 1 -ar 16000 -f s16le` -> 16 kHz mono PCM, what Whisper wants."""
    raise NotImplementedError


async def extract_thumbnails(video_path: str, out_dir: str, marks_pct: list[int]) -> list[str]:
    raise NotImplementedError
