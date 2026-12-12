"""
پردازش ناهمزمان برای بهبود عملکرد
"""

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any

from loguru import logger

from ragbot.utils.batch_processor import bounded_map, bounded_worker_count
from ragbot.utils.native_inference import NativeInferenceGate


class AsyncProcessor:
    """پردازش ناهمزمان"""

    def __init__(self, max_workers: int = 4) -> None:
        """Initialize async processor"""
        self.max_workers = bounded_worker_count(max_workers)
        self.executor = ThreadPoolExecutor(max_workers=self.max_workers)
        self._thread_gate = NativeInferenceGate(
            max_waiters=self.max_workers, max_workers=self.max_workers, executor=self.executor,
        )
        self._shutdown_lock = asyncio.Lock()
        self._closed = False

    async def process_documents_async(
        self, documents: list[Any], process_func: Callable[[Any], Awaitable[Any]]
    ) -> list[Any]:
        """پردازش ناهمزمان اسناد"""
        return await bounded_map(
            documents, process_func, self.max_workers, return_exceptions=True
        )

    async def batch_process(
        self,
        items: list[Any],
        process_func: Callable[[list[Any]], Awaitable[list[Any]]],
        batch_size: int = 10,
    ) -> list[Any]:
        """پردازش دسته‌ای"""
        try:
            results = []

            # تقسیم به دسته‌ها
            for i in range(0, len(items), batch_size):
                batch = items[i : i + batch_size]

                # پردازش دسته
                batch_result = await process_func(batch)
                results.extend(batch_result)

            return results
        except Exception as e:
            logger.error(f"Error in batch processing: {e}")
            return []

    async def parallel_execute(
        self, tasks: list[Awaitable[Any]], max_concurrent: int = 5
    ) -> list[Any]:
        """اجرای موازی با محدودیت"""
        # Caller-supplied Tasks are already running and cannot be admitted here.
        # This helper owns only the coroutine objects supplied to it.
        async def execute(task: Awaitable[Any]) -> Any:
            return await task

        try:
            if any(isinstance(task, asyncio.Future) for task in tasks):
                raise ValueError("Pass unscheduled coroutines, not running tasks")
            return await bounded_map(tasks, execute, max_concurrent)
        except Exception as error:
            logger.error("Parallel execution failed: {}", type(error).__name__)
            return []
        finally:
            # Close unconsumed coroutine inputs after cancellation/error. Workers
            # have been drained before this block runs.
            for task in tasks:
                if inspect.iscoroutine(task) and inspect.getcoroutinestate(task) == inspect.CORO_CREATED:
                    task.close()

    def run_in_thread(
        self, func: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> Awaitable[Any]:
        """Return unscheduled bounded work; admission happens when awaited."""
        return self._thread_gate.run(partial(func, *args, **kwargs))

    async def shutdown(self) -> None:
        """Reject queued work, drain actual workers, then close the pool once."""
        async with self._shutdown_lock:
            if self._closed:
                return
            await self._thread_gate.close()
            # No submitted worker remains, so shutdown does not wait on user work.
            self.executor.shutdown(wait=True)
            self._closed = True
