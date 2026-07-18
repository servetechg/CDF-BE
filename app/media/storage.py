"""MinIO/S3: `tmp/{asset}/` -> `processed/{asset}/`. See §8.

Temp is scratch and always deleted; only `processed/` artifacts get a
retention TTL (`media/retention.py`).
"""

from __future__ import annotations


async def upload_tmp(asset_id: str, local_path: str, key: str) -> str:
    raise NotImplementedError


async def promote_to_processed(asset_id: str) -> None:
    """Moves everything under `tmp/{asset}/` to `processed/{asset}/`."""
    raise NotImplementedError


async def delete_tmp(asset_id: str) -> None:
    """Called on success AND on failure. Non-negotiable."""
    raise NotImplementedError
