"""Bound native model work in the supported single serving event loop.

A caller timeout/cancellation cannot interrupt a running native function.
The executor future owns its permit until completion, independently of
the caller. A small FIFO admission window bounds queued callers.
"""

from __future__ import annotations

import asyncio
import contextvars
import math
import threading
from typing import TYPE_CHECKING, TypeVar
from weakref import WeakValueDictionary

from ragbot.utils.runtime_admission import RuntimeCapacityError

if TYPE_CHECKING:
    from collections.abc import Callable
    from concurrent.futures import Executor

_T = TypeVar("_T")
NATIVE_MAX_WAITERS = 8


class NativeInferenceBusy(RuntimeCapacityError):
    """The local native inference admission window is full."""


class NativeInferenceGate:
    """One native worker and a bounded number of FIFO waiters per loop."""

    def __init__(self, max_waiters: int = NATIVE_MAX_WAITERS, *,
                 max_workers: int = 1, executor: Executor | None = None) -> None:
        if max_waiters < 0 or not 1 <= max_workers <= 16:
            raise ValueError("Invalid native admission limits")
        self._capacity = max_workers + max_waiters
        self._executor = executor
        self._admitted = 0
        self._lock = asyncio.Semaphore(max_workers)
        self._closing = False
        self._idle = asyncio.Event()
        self._idle.set()

    async def drain(self) -> None:
        await self._idle.wait()

    async def close(self) -> None:
        self._closing = True
        await self.drain()

    def reopen(self) -> None:
        if self._admitted:
            raise RuntimeError("Cannot reopen an active native gate")
        self._closing = False

    def _release_admission(self) -> None:
        self._admitted -= 1
        if not self._admitted:
            self._idle.set()

    @property
    def admitted(self) -> int:
        """Active worker (if any) plus admitted waiting callers."""
        return self._admitted

    async def run(self, operation: Callable[[], _T], *, timeout: float | None = None) -> _T:
        """Apply one elapsed deadline to both admission wait and execution."""
        if timeout is not None and (not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("Native inference timeout must be finite and positive")
        if self._closing:
            raise NativeInferenceBusy("Native inference is shutting down")
        if self._admitted >= self._capacity:
            raise NativeInferenceBusy("Native inference capacity is busy")
        self._admitted += 1
        self._idle.clear()
        acquired = False
        dispatched = False
        try:
            async with asyncio.timeout(timeout):
                await self._lock.acquire()
                acquired = True
                if self._closing:
                    raise NativeInferenceBusy("Native inference is shutting down")
                # Do not wrap the executor future in a cancellable Task. Its
                # completion, not the lifetime of the awaiting caller, releases
                # the permit. Preserve request context as asyncio.to_thread does.
                context = contextvars.copy_context()
                future = asyncio.get_running_loop().run_in_executor(
                    self._executor, context.run, operation
                )

                def completed(done: asyncio.Future[_T]) -> None:
                    self._release_admission()
                    self._lock.release()
                    if not done.cancelled():
                        done.exception()  # Observe late native failures.

                future.add_done_callback(completed)
                dispatched = True
                return await asyncio.shield(future)
        finally:
            if not dispatched:
                self._release_admission()
                if acquired:
                    self._lock.release()


_GATES: WeakValueDictionary[asyncio.AbstractEventLoop, NativeInferenceGate] = WeakValueDictionary()
_GATES_GUARD = threading.Lock()


def current_native_gate() -> NativeInferenceGate:
    """Share capacity across model instances in one serving event loop."""
    loop = asyncio.get_running_loop()
    with _GATES_GUARD:
        gate = _GATES.get(loop)
        if gate is None:
            gate = NativeInferenceGate()
            _GATES[loop] = gate
        return gate


async def run_native(operation: Callable[[], _T], *, timeout: float | None = None) -> _T:
    return await current_native_gate().run(operation, timeout=timeout)
