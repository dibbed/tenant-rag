"""Single-loop bounded admission for managed operations and remote providers."""
from __future__ import annotations

import asyncio
import contextvars
import threading
from contextlib import contextmanager
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

if TYPE_CHECKING:
    from collections.abc import Iterator

SERVICE_CAPACITY = 8
SERVICE_TENANT_CAPACITY = 2
PROVIDER_CAPACITY = 4
PROVIDER_TENANT_CAPACITY = 2
_TENANT: contextvars.ContextVar[str | None] = contextvars.ContextVar("runtime_tenant", default=None)


class RuntimeCapacityError(RuntimeError):
    """Retryable overload or shutdown; never contains request data."""


class RuntimeAdmission:
    """Reject excess work without allocating an unbounded waiting queue."""

    def __init__(self, capacity: int, per_tenant: int) -> None:
        if not 0 < per_tenant <= capacity:
            raise ValueError("Invalid runtime admission capacity")
        self.capacity = capacity
        self.per_tenant = per_tenant
        self.active = 0
        self._tenants: dict[str | None, int] = {}
        self.closing = False
        self._idle = asyncio.Event()
        self._idle.set()

    @contextmanager
    def admit(self, tenant_id: str | None) -> Iterator[None]:
        if self.closing:
            raise RuntimeCapacityError("Runtime is shutting down")
        count = self._tenants.get(tenant_id, 0)
        if self.active >= self.capacity or count >= self.per_tenant:
            raise RuntimeCapacityError("Runtime capacity is busy")
        self.active += 1
        self._tenants[tenant_id] = count + 1
        self._idle.clear()
        token = _TENANT.set(tenant_id)
        try:
            yield
        finally:
            _TENANT.reset(token)
            self.active -= 1
            remaining = self._tenants[tenant_id] - 1
            if remaining:
                self._tenants[tenant_id] = remaining
            else:
                del self._tenants[tenant_id]
            if not self.active:
                self._idle.set()

    async def close(self) -> None:
        self.closing = True
        await self._idle.wait()


_PROVIDER_GATES: WeakValueDictionary[asyncio.AbstractEventLoop, RuntimeAdmission] = WeakValueDictionary()
_PROVIDER_GUARD = threading.Lock()


def current_provider_gate() -> RuntimeAdmission:
    loop = asyncio.get_running_loop()
    with _PROVIDER_GUARD:
        gate = _PROVIDER_GATES.get(loop)
        if gate is None:
            gate = RuntimeAdmission(PROVIDER_CAPACITY, PROVIDER_TENANT_CAPACITY)
            _PROVIDER_GATES[loop] = gate
        return gate


@contextmanager
def provider_slot() -> Iterator[None]:
    with current_provider_gate().admit(_TENANT.get()):
        yield
