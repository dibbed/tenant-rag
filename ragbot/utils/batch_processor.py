"""
Batch processing utilities optimized for throughput and memory usage.
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Sequence
from typing import Any, TypeVar

from loguru import logger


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
    iterator = iter(enumerate(items))
    results: list[tuple[int, _Result]] = []

    async def worker() -> None:
        for index, item in iterator:
            try:
                result = await mapper(item)
            except Exception as error:
                if not return_exceptions:
                    raise
                logger.warning("Batch item failed: {}", type(error).__name__)
            else:
                results.append((index, result))

    workers = [asyncio.create_task(worker()) for _ in range(count)]
    try:
        await asyncio.gather(*workers)
    finally:
        for task in workers:
            if not task.done():
                task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
    if preserve_order:
        results.sort(key=lambda result: result[0])
    return [result for _, result in results]


async def map_concurrent(
    items: Iterable[Any],
    mapper: Callable[[Any], Awaitable[Any]],
    concurrency: int = 10,
) -> list[Any]:
    """Map with bounded lazy workers, keeping completion-order successes."""
    return await bounded_map(
        items, mapper, concurrency, preserve_order=False, return_exceptions=True
    )
