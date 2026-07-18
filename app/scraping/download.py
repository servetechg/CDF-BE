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
from app.scraping.errors import ScrapeFailed


def _s3_client() -> Any:
    # boto3 has no public client type to annotate with (no type stubs dependency).
    return boto3.client(
        "s3",
        endpoint_url=settings.object_storage_endpoint,
        aws_access_key_id=settings.object_storage_access_key,
        aws_secret_access_key=settings.object_storage_secret_key,
    )


async def download_to_storage(url: str, object_key: str) -> int:
    """Streams `url` to `tmp/{object_key}` in `OBJECT_STORAGE_BUCKET`.

    Returns the number of bytes written. Raises `ScrapeFailed` if the download
    exceeds `MEDIA_MAX_UPLOAD_BYTES` — the partial temp file is always cleaned
    up, on that path and on any other exception.
    """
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
                        raise ScrapeFailed(
                            f"download of {url} exceeded size cap "
                            f"({settings.media_max_upload_bytes} bytes)"
                        )
                    f.write(chunk)

        await asyncio.to_thread(
            _s3_client().upload_file, tmp_path, settings.object_storage_bucket, key
        )
    finally:
        os.remove(tmp_path)
        await client.cleanup()

    return total
