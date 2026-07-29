"""Concurrent network work, sequential DB writes. See Docs/Plans/09.

The single rule that makes this safe: an `AsyncSession` is NOT safe for
concurrent coroutines. `work` therefore does network I/O ONLY and returns
plain data; every session touch happens in `on_batch`, which runs alone
between gathers and owns the commit. Violating that produces
`InterfaceError`/"another operation is in progress" under load,
intermittently — not on every run, which makes it nasty to track down.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence

from app.infra.logging import get_logger

log = get_logger(__name__)

type BatchResult[T, R] = tuple[T, R | None, str | None]  # (item, result, error)


async def run_batched[T, R](
    items: Sequence[T],
    work: Callable[[T], Awaitable[R]],
    on_batch: Callable[[list[BatchResult]], Awaitable[None]],
    *,
    concurrency: int,
    batch_size: int,
    label: str,
    retries: int = 0,
) -> tuple[int, int]:
    """Runs `work` over `items` with bounded concurrency, `batch_size` at a
    time, handing each finished batch to `on_batch` before starting the next.
    Never raises for a single item's failure — that item's error slot is
    populated instead, so batch-mates still get processed and persisted.

    Returns `(ok_count, fail_count)`.
    """
    sem = asyncio.Semaphore(concurrency)

    async def _guarded(item: T) -> BatchResult:
        async with sem:
            last: str | None = None
            for attempt in range(retries + 1):
                try:
                    return item, await work(item), None
                except Exception as exc:
                    last = f"{type(exc).__name__}: {exc}"[:500]
                    if attempt < retries:
                        await asyncio.sleep(2**attempt)
            return item, None, last

    ok = failed = 0
    total = len(items)
    for start in range(0, total, batch_size):
        batch = list(items[start : start + batch_size])
        results = await asyncio.gather(*(_guarded(i) for i in batch))
        await on_batch(list(results))
        ok += sum(1 for _, _, e in results if e is None)
        failed += sum(1 for _, _, e in results if e is not None)
        log.info(
            f"{label}.batch", done=min(start + batch_size, total), total=total,
            ok=ok, failed=failed,
        )
    log.info(f"{label}.stage.done", total=total, ok=ok, failed=failed)
    return ok, failed
