"""`run_batched` — the concurrency/retry/batching primitive behind every
staged pipeline phase (hydrate/download/score). See Docs/Plans/09.
"""

from __future__ import annotations

import asyncio

import pytest
from app.pipeline import batching as batching_module
from app.pipeline.batching import BatchResult, run_batched


def _no_retry_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    """Retry backoff (`2**attempt` seconds) is real behavior worth keeping in
    production but must not slow down these two retry tests specifically —
    applied only here, not suite-wide, so it can't mask the concurrency
    test's own `asyncio.sleep` (same global module)."""

    async def instant_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(batching_module.asyncio, "sleep", instant_sleep)


async def test_run_batched_respects_concurrency_limit() -> None:
    live = 0
    max_live = 0
    lock = asyncio.Lock()

    async def work(item: int) -> int:
        nonlocal live, max_live
        async with lock:
            live += 1
            max_live = max(max_live, live)
        await asyncio.sleep(0.01)
        async with lock:
            live -= 1
        return item * 2

    async def on_batch(results: list[BatchResult]) -> None:
        pass

    ok, failed = await run_batched(
        list(range(20)), work, on_batch, concurrency=3, batch_size=20, label="test"
    )
    assert max_live <= 3
    assert (ok, failed) == (20, 0)


async def test_run_batched_calls_on_batch_once_per_batch() -> None:
    batch_calls: list[list[BatchResult]] = []

    async def work(item: int) -> int:
        return item

    async def on_batch(results: list[BatchResult]) -> None:
        batch_calls.append(results)

    await run_batched(list(range(10)), work, on_batch, concurrency=5, batch_size=4, label="test")
    assert len(batch_calls) == 3  # 4 + 4 + 2
    assert [len(b) for b in batch_calls] == [4, 4, 2]


async def test_run_batched_isolates_a_raising_item() -> None:
    async def work(item: int) -> int:
        if item == 2:
            raise ValueError("boom")
        return item

    seen: list[BatchResult] = []

    async def on_batch(results: list[BatchResult]) -> None:
        seen.extend(results)

    ok, failed = await run_batched(
        [1, 2, 3], work, on_batch, concurrency=3, batch_size=3, label="test"
    )
    assert (ok, failed) == (2, 1)
    by_item = {item: (result, error) for item, result, error in seen}
    assert by_item[1] == (1, None)
    assert by_item[3] == (3, None)
    result, error = by_item[2]
    assert result is None
    assert error is not None and "boom" in error


async def test_run_batched_retries_before_giving_up(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_retry_backoff(monkeypatch)
    attempts: dict[int, int] = {}

    async def work(item: int) -> int:
        attempts[item] = attempts.get(item, 0) + 1
        if attempts[item] < 3:
            raise RuntimeError("transient")
        return item

    async def on_batch(results: list[BatchResult]) -> None:
        pass

    ok, failed = await run_batched(
        [1], work, on_batch, concurrency=1, batch_size=1, label="test", retries=2
    )
    assert (ok, failed) == (1, 0)
    assert attempts[1] == 3  # 1 initial attempt + 2 retries


async def test_run_batched_reports_failure_after_exhausting_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _no_retry_backoff(monkeypatch)

    async def work(item: int) -> int:
        raise RuntimeError("always fails")

    async def on_batch(results: list[BatchResult]) -> None:
        pass

    ok, failed = await run_batched(
        [1], work, on_batch, concurrency=1, batch_size=1, label="test", retries=1
    )
    assert (ok, failed) == (0, 1)
