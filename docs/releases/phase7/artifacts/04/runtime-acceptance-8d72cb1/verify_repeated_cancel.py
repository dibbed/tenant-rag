import asyncio
import json
import os
import threading

os.environ.update(
    {
        "PYTHONPATH": os.getcwd(),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "CUDA_VISIBLE_DEVICES": "",
        "TORCH_DEVICE": "cpu",
        "ENABLE_REDIS": "false",
        "TESTING": "true",
        "DATABASE_URL": "sqlite:///:memory:",
        "OPENAI_API_KEY": "",
        "OPENROUTER_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
        "TEST_REDIS_URL": "",
    }
)
from ragbot.utils.native_inference import NativeInferenceBusy, NativeInferenceGate


async def run():
    gate = NativeInferenceGate(max_waiters=4)
    loop = asyncio.get_running_loop()
    threads = set()
    dispatched = 0
    peak = 0
    native_active = 0
    native_peak = 0
    guard = threading.Lock()
    for _ in range(25):
        started = asyncio.Event()
        release = threading.Event()

        def work(started=started, release=release):
            nonlocal dispatched, native_active, native_peak
            with guard:
                threads.add(threading.get_ident())
                dispatched += 1
                native_active += 1
                native_peak = max(native_peak, native_active)
            try:
                loop.call_soon_threadsafe(started.set)
                assert release.wait(5)
            finally:
                with guard:
                    native_active -= 1

        active = asyncio.create_task(gate.run(work))
        waiters = []
        try:
            await asyncio.wait_for(started.wait(), 2)
            active.cancel()
            await asyncio.gather(active, return_exceptions=True)
            waiters = [asyncio.create_task(gate.run(lambda: None)) for _ in range(4)]
            await asyncio.sleep(0)
            peak = max(peak, gate.admitted)
            assert gate.admitted == 5
            try:
                await gate.run(lambda: None)
                raise AssertionError("excess admitted")
            except NativeInferenceBusy:
                pass
            for task in waiters:
                task.cancel()
            await asyncio.gather(*waiters, return_exceptions=True)
            assert gate.admitted == 1
        finally:
            release.set()
            await asyncio.gather(active, *waiters, return_exceptions=True)
            await asyncio.wait_for(gate.drain(), 2)
        assert gate.admitted == 0
    assert dispatched == 25 and native_peak == 1 and native_active == 0
    assert len(threads) <= min(32, (os.cpu_count() or 1) + 4)
    assert len(asyncio.all_tasks()) == 1
    await gate.close()
    print(
        json.dumps(
            {
                "cycles": 25,
                "queued_cancelled": 100,
                "active_cancelled": 25,
                "overload_rejected": 25,
                "actual_dispatched": dispatched,
                "unique_worker_threads": len(threads),
                "peak_native_active": native_peak,
                "peak_admitted": peak,
                "remaining_tasks": len(asyncio.all_tasks()) - 1,
                "remaining_admitted": gate.admitted,
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(run())
