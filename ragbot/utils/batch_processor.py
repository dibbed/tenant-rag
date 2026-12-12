"""
Batch processing utilities optimized for throughput and memory usage.
"""

import asyncio
import threading
from collections.abc import Awaitable, Callable, Iterable, Sequence
from typing import Any, TypeVar
from weakref import WeakKeyDictionary

from loguru import logger

from ragbot.utils.runtime_admission import RuntimeCapacityError


async def process_in_batches(
    items: Sequence[Any],
    batch_size: int,
    handler: Callable[[list[Any]], Awaitable[list[Any]]],
) -> list[Any]:
    """Process items in batches using an async handler.

    Args:
        items: Items to process
        batch_size: Maximum batch size
        handler: Async function that accepts a list of items and returns list of results

    Returns:
        List of results from all batches in order
    """
    if type(batch_size) is not int or batch_size <= 0:
        raise ValueError("Batch size must be a positive integer")
    results: list[Any] = []
    try:
        for start in range(0, len(items), batch_size):
            batch = list(items[start : start + batch_size])
            batch_result = await handler(batch)
            if batch_result:
                results.extend(batch_result)
    except Exception as e:
        logger.error(f"Error processing batches: {e}")
    return results


MAX_BATCH_WORKERS = 16
MAX_AGGREGATE_BATCH_WORKERS = 32
MAX_BATCH_ITEMS = 10_000
_ACTIVE_BATCH_WORKERS: WeakKeyDictionary[asyncio.AbstractEventLoop, int] = WeakKeyDictionary()
_BATCH_LOCK = threading.Lock()

_Item = TypeVar("_Item")
_Result = TypeVar("_Result")


def bounded_worker_count(concurrency: int) -> int:
    """Clamp worker count, reject nonpositive/noninteger input."""
    if type(concurrency) is not int or concurrency <= 0:
        raise ValueError("Concurrency must be a positive integer")
    return min(MAX_BATCH_WORKERS, concurrency)


async def bounded_map(
    items: Iterable[_Item],
    mapper: Callable[[_Item], Awaitable[_Result]],
    concurrency: int,
    *,
    preserve_order: bool = True,
    return_exceptions: bool = False,
) -> list[_Result]:
    """Consume lazily with a fixed set of workers, draining on failure/cancel."""
    count = bounded_worker_count(concurrency)
    loop = asyncio.get_running_loop()
    with _BATCH_LOCK:
        used = _ACTIVE_BATCH_WORKERS.get(loop, 0)
        if used + count > MAX_AGGREGATE_BATCH_WORKERS:
            raise RuntimeCapacityError("Aggregate batch capacity is busy")
        _ACTIVE_BATCH_WORKERS[loop] = used + count
    workers: list[asyncio.Task[None]] = []
    try:
        # Sized collections can be rejected without processing any item.
        if isinstance(items, Sequence) and len(items) > MAX_BATCH_ITEMS:
            raise ValueError("Batch item limit exceeded")
        iterator = iter(enumerate(items))
        results: list[tuple[int, _Result]] = []

        async def worker() -> None:
            for index, item in iterator:
                if index >= MAX_BATCH_ITEMS:
                    raise ValueError("Batch item limit exceeded")
                try:
                    result = await mapper(item)
                except RuntimeCapacityError:
                    raise
                except Exception as error:
                    if not return_exceptions:
                        raise
                    logger.warning("Batch item failed: {}", type(error).__name__)
                else:
                    results.append((index, result))

        workers = [asyncio.create_task(worker()) for _ in range(count)]
        await asyncio.gather(*workers)
        if preserve_order:
            results.sort(key=lambda result: result[0])
        return [result for _, result in results]
    finally:
        for task in workers:
            if not task.done():
                task.cancel()
        # Even repeated cancellation cannot publish a false idle state.
        drain = asyncio.gather(*workers, return_exceptions=True)
        cancelled = False
        while not drain.done():
            try:
                await asyncio.shield(drain)
            except asyncio.CancelledError:
                cancelled = True
        with _BATCH_LOCK:
            remaining = _ACTIVE_BATCH_WORKERS[loop] - count
            if remaining:
                _ACTIVE_BATCH_WORKERS[loop] = remaining
            else:
                del _ACTIVE_BATCH_WORKERS[loop]
        if cancelled:
            raise asyncio.CancelledError


async def map_concurrent(
    items: Iterable[Any],
    mapper: Callable[[Any], Awaitable[Any]],
    concurrency: int = 10,
) -> list[Any]:
    """Map with bounded lazy workers, keeping completion-order successes."""
    return await bounded_map(
        items, mapper, concurrency, preserve_order=False, return_exceptions=True
    )
