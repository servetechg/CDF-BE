"""Stream a media URL to object storage, size-capped. See
Docs/Plans/01-scraping-crawlee.md, Step 2.

Uses the same HTTP client as `engine.py`'s http-tier crawler
(`CurlImpersonateHttpClient`), independent of any crawler run — this is a
plain download, not a crawl. Bytes are spooled to a local temp file while
streaming (so the size cap can abort mid-download without ever holding the
whole file in memory), then handed to boto3 in a thread so the event loop
isn't blocked by a synchronous upload.

Writes under the `tmp/` prefix so `media/retention.py`'s cleanup (temp is
always deleted, success or failure) applies to scraped downloads too.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from typing import Any

import boto3
from crawlee.http_clients import CurlImpersonateHttpClient

from app.config import settings
from app.infra.logging import get_logger
from app.scraping.errors import ScrapeFailed

log = get_logger(__name__)


def _s3_client() -> Any:
    # boto3 has no public client type to annotate with (no type stubs dependency).
    return boto3.client(
        "s3",
        endpoint_url=settings.object_storage_endpoint,
        aws_access_key_id=settings.object_storage_access_key,
        aws_secret_access_key=settings.object_storage_secret_key,
    )


async def upload_file_to_storage(local_path: str, object_key: str) -> None:
    """Upload a local file to `object_key` in `OBJECT_STORAGE_BUCKET`. Shared
    by the raw streamer below and `app.platforms.ytdlp` (Docs/Plans/04-ytdlp-download.md)."""
    await asyncio.to_thread(
        _s3_client().upload_file, local_path, settings.object_storage_bucket, object_key
    )
    log.info("storage.upload.ok", key=object_key, local_path=local_path)


async def download_to_storage(url: str, object_key: str) -> int:
    """Streams `url` to `tmp/{object_key}` in `OBJECT_STORAGE_BUCKET`.

    Returns the number of bytes written. Raises `ScrapeFailed` if the download
    exceeds `MEDIA_MAX_UPLOAD_BYTES` — the partial temp file is always cleaned
    up, on that path and on any other exception.
    """
    log.info("download.stream.start", url=url)
    client = CurlImpersonateHttpClient()
    total = 0
    key = f"tmp/{object_key}"

    fd, tmp_path = tempfile.mkstemp(prefix="scrape-dl-")
    os.close(fd)
    try:
        async with client.stream(url) as response:
            with open(tmp_path, "wb") as f:
                async for chunk in response.read_stream():
                    total += len(chunk)
                    if total > settings.media_max_upload_bytes:
                        log.error(
                            "download.stream.fail",
                            url=url,
                            error="exceeded size cap",
                            bytes_so_far=total,
                        )
                        raise ScrapeFailed(
                            f"download of {url} exceeded size cap "
                            f"({settings.media_max_upload_bytes} bytes)"
                        )
                    f.write(chunk)

        await upload_file_to_storage(tmp_path, key)
    except Exception as exc:
        if not isinstance(exc, ScrapeFailed):
            log.error("download.stream.fail", url=url, error=str(exc))
        raise
    finally:
        os.remove(tmp_path)
        await client.cleanup()

    log.info("download.stream.ok", url=url, bytes=total, key=key)
    return total
