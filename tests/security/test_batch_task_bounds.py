"""Bulk helpers must not allocate a task per input."""
import asyncio

import pytest

from ragbot.utils.async_processor import AsyncProcessor
from ragbot.utils.batch_processor import map_concurrent


async def test_map_concurrent_consumes_input_lazily_and_bounds_tasks():
    entered = asyncio.Event()
    release = asyncio.Event()
    consumed = 0
    active = 0
    peak = 0

    def items():
        nonlocal consumed
        for item in range(100):
            consumed += 1
            yield item

    async def mapper(item):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        if active == 3:
            entered.set()
        try:
            await release.wait()
            return item
        finally:
            active -= 1

    baseline = set(asyncio.all_tasks())
    task = asyncio.create_task(map_concurrent(items(), mapper, concurrency=3))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        assert consumed <= 3
        assert len(set(asyncio.all_tasks()) - baseline) <= 4
    finally:
        release.set()
        results = await asyncio.wait_for(task, 3)
    assert sorted(results) == list(range(100))
    assert peak == 3


async def test_async_processor_document_worker_limit_and_order():
    processor = AsyncProcessor(max_workers=2)
    release = asyncio.Event()
    entered = asyncio.Event()
    active = 0
    peak = 0

    async def mapper(item):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        if active == 2:
            entered.set()
        try:
            await release.wait()
            return item
        finally:
            active -= 1

    baseline = set(asyncio.all_tasks())
    task = asyncio.create_task(processor.process_documents_async(list(range(100)), mapper))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        assert len(set(asyncio.all_tasks()) - baseline) <= 3
        assert peak == 2
    finally:
        release.set()
        result = await asyncio.wait_for(task, 3)
        await processor.shutdown()
    assert result == list(range(100))


async def test_parallel_execute_bounded_tasks_and_cancellation():
    processor = AsyncProcessor(max_workers=2)
    release = asyncio.Event()
    entered = asyncio.Event()
    active = 0

    async def mapper(item):
        nonlocal active
        active += 1
        if active == 2:
            entered.set()
        try:
            await release.wait()
            return item
        finally:
            active -= 1

    baseline = set(asyncio.all_tasks())
    calls = [mapper(i) for i in range(100)]
    task = asyncio.create_task(processor.parallel_execute(calls, max_concurrent=2))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        assert len(set(asyncio.all_tasks()) - baseline) <= 3
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert active == 0
        assert all(call.cr_frame is None for call in calls)
    finally:
        release.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        for call in calls:
            call.close()
        await processor.shutdown()


async def test_map_concurrent_cancel_drains_workers():
    started = asyncio.Event()
    active = 0

    async def mapper(_item):
        nonlocal active
        active += 1
        started.set()
        try:
            await asyncio.sleep(10)
        finally:
            active -= 1

    task = asyncio.create_task(map_concurrent(range(100), mapper, concurrency=2))
    try:
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert active == 0
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
