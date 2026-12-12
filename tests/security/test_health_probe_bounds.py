"""Health probe ownership and secret redaction (P7-04-04).

The Telegram probe runs from the reachable health endpoints. It must not create
a private thread pool per probe and it must not put the bot token into a health
record or a log line, because a request failure carries the request URL.
"""

from __future__ import annotations

import concurrent.futures
import unittest.mock

import pytest
import requests

from ragbot.configs.settings import settings
from ragbot.outputs import health as health_module
from ragbot.outputs.health import HealthChecker, HealthStatus

TOKEN = "123456789:AAH-synthetic-token-for-redaction-test"
CANARY = "upstream-body-canary-value"


class _OkResponse:
    status_code = 200

    @staticmethod
    def json() -> dict[str, object]:
        return {"ok": True, "result": {"username": "synthetic_bot", "id": 1}}


@pytest.fixture(autouse=True)
def bot_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give every probe the same synthetic token."""
    monkeypatch.setattr(settings, "bot_token", TOKEN, raising=False)


@pytest.fixture
def checker() -> HealthChecker:
    return HealthChecker()


async def test_repeated_probes_do_not_grow_the_pool_count(
    checker: HealthChecker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Probes may reuse the shared worker but must not own one per call."""
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: _OkResponse())
    real_pool = concurrent.futures.ThreadPoolExecutor
    created: list[object] = []

    def _counting_pool(*args: object, **kwargs: object) -> object:
        created.append(args)
        return real_pool(*args, **kwargs)

    monkeypatch.setattr(concurrent.futures, "ThreadPoolExecutor", _counting_pool)

    for _ in range(3):
        health = await checker.check_telegram_api()
        assert health.status == HealthStatus.HEALTHY

    assert len(created) <= 1


async def test_failed_probe_does_not_leak_the_bot_token(
    checker: HealthChecker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A request failure carries the URL, so the token must be redacted."""
    calls: list[str] = []

    class _Recorder:
        def debug(self, *args: object, **kwargs: object) -> None:
            calls.append(repr(args) + repr(kwargs))

        def info(self, *args: object, **kwargs: object) -> None:
            calls.append(repr(args) + repr(kwargs))

        def warning(self, *args: object, **kwargs: object) -> None:
            calls.append(repr(args) + repr(kwargs))

        def error(self, *args: object, **kwargs: object) -> None:
            calls.append(repr(args) + repr(kwargs))

    def _raise(*_args: object, **_kwargs: object) -> None:
        # Any non-Timeout, non-ConnectionError request failure reaches the
        # generic branch, which must still redact the URL that carries the token.
        raise requests.exceptions.RequestException(
            f"HTTPSConnectionPool: Max retries exceeded with url: /bot{TOKEN}/getMe"
        )

    monkeypatch.setattr(requests, "get", _raise)
    with unittest.mock.patch.object(health_module, "logger", _Recorder()):
        health = await checker.check_telegram_api()

    assert health.status == HealthStatus.UNHEALTHY
    assert TOKEN not in (health.error_message or "")
    assert calls
    assert all(TOKEN not in line for line in calls)


async def test_http_error_body_is_not_echoed(
    checker: HealthChecker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An upstream error body must not become a public health message."""

    class _ErrorResponse:
        status_code = 500
        text = CANARY

        @staticmethod
        def json() -> dict[str, object]:
            return {}

    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: _ErrorResponse())

    health = await checker.check_telegram_api()

    assert health.status == HealthStatus.UNHEALTHY
    assert CANARY not in (health.error_message or "")
