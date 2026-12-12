"""Native work must remain bounded when asynchronous callers disappear."""
import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from ragbot.rag.embeddings.st_embedder import STEmbedder
from ragbot.rag.qa.chain import QAChain
from ragbot.rag.retrieve.query_expansion import QueryExpander
from ragbot.rag.retrieve.reranker import CrossEncoderReranker


def local_chain(pipe):
    chain = QAChain(llm_provider="hf_local")
    chain._hf_pipeline = pipe
    return chain


async def test_cancelled_generation_keeps_shared_native_permit():
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    second_started = asyncio.Event()

    def first_call(*_args, **_kwargs):
        loop.call_soon_threadsafe(started.set)
        release.wait(5)
        return [{"generated_text": "old"}]

    def second_call(*_args, **_kwargs):
        loop.call_soon_threadsafe(second_started.set)
        return [{"generated_text": "new"}]

    first_pipe, second_pipe = Mock(side_effect=first_call), Mock(side_effect=second_call)
    first, second = local_chain(first_pipe), local_chain(second_pipe)
    task = asyncio.create_task(first._generate_hf_local_answer("first"))
    follower = None
    try:
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        follower = asyncio.create_task(second._generate_hf_local_answer("second"))
        await asyncio.sleep(.05)
        assert not second_started.is_set()
    finally:
        release.set()
        if follower is not None:
            assert await asyncio.wait_for(follower, 3) == "new"
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_generation_and_reranker_share_native_capacity():
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    generation_started = asyncio.Event()
    reranker = CrossEncoderReranker(enable_model_load=False)

    def predict(_pairs):
        loop.call_soon_threadsafe(started.set)
        release.wait(5)
        return np.array([.9])

    def generate(*_args, **_kwargs):
        loop.call_soon_threadsafe(generation_started.set)
        return [{"generated_text": "new"}]

    reranker.model = SimpleNamespace(predict=predict)
    task = asyncio.create_task(reranker._predict_async([("q", "doc")]))
    follower = None
    try:
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        follower = asyncio.create_task(local_chain(Mock(side_effect=generate))._generate_hf_local_answer("q"))
        await asyncio.sleep(.05)
        assert not generation_started.is_set()
    finally:
        release.set()
        if follower is not None:
            assert await asyncio.wait_for(follower, 3) == "new"
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_ai_query_expansion_runs_native_model_off_event_loop():
    main_thread = threading.get_ident()
    calls = []

    def encode(texts):
        calls.append(threading.get_ident())
        return np.ones((len(texts), 2))

    expander = QueryExpander(enable_ai_expansion=False)
    expander.enable_ai_expansion = True
    expander.ai_model = SimpleNamespace(encode=encode)
    result = await expander.expand_query("چیست پایتون", "synonym")
    assert len(result) > 1
    assert calls and all(thread != main_thread for thread in calls)


async def test_st_lazy_model_load_runs_off_event_loop(monkeypatch):
    main_thread = threading.get_ident()
    load_threads = []
    embedder = STEmbedder()

    def load():
        load_threads.append(threading.get_ident())
        embedder._model = SimpleNamespace(encode=lambda texts, **_kw: np.ones((len(texts), 2)))

    monkeypatch.setattr(embedder, "_load", load)
    assert await embedder.embed_texts(["synthetic"]) == [[1.0, 1.0]]
    assert load_threads and all(thread != main_thread for thread in load_threads)


async def test_native_gate_rejects_full_queue_and_cancels_waiter():
    from ragbot.utils.native_inference import NativeInferenceBusy, NativeInferenceGate

    gate = NativeInferenceGate(max_waiters=1)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    queued_operation = Mock(return_value="queued")

    def blocked():
        loop.call_soon_threadsafe(started.set)
        release.wait(5)
        return "active"

    active = asyncio.create_task(gate.run(blocked))
    queued = None
    try:
        await asyncio.wait_for(started.wait(), 2)
        queued = asyncio.create_task(gate.run(queued_operation))
        await asyncio.sleep(0)
        assert gate.admitted == 2
        with pytest.raises(NativeInferenceBusy):
            await gate.run(Mock())
        queued.cancel()
        with pytest.raises(asyncio.CancelledError):
            await queued
        assert gate.admitted == 1
        queued_operation.assert_not_called()
    finally:
        release.set()
        assert await asyncio.wait_for(active, 3) == "active"
        if queued is not None and not queued.done():
            queued.cancel()
            await asyncio.gather(queued, return_exceptions=True)
    assert gate.admitted == 0
    assert await gate.run(lambda: "recovered") == "recovered"


async def test_native_deadline_retains_active_worker_until_late_failure():
    from ragbot.utils.native_inference import NativeInferenceBusy, NativeInferenceGate

    gate = NativeInferenceGate(max_waiters=0)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()

    def blocked():
        loop.call_soon_threadsafe(started.set)
        release.wait(5)
        raise ValueError("synthetic native failure")

    task = asyncio.create_task(gate.run(blocked, timeout=.2))
    try:
        await asyncio.wait_for(started.wait(), 1)
        with pytest.raises(TimeoutError):
            await task
        assert gate.admitted == 1
        with pytest.raises(NativeInferenceBusy):
            await gate.run(Mock())
    finally:
        release.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    async with asyncio.timeout(3):
        while gate.admitted:
            await asyncio.sleep(.01)
    assert await gate.run(lambda: "recovered") == "recovered"


async def test_native_deadline_covers_queue_without_dispatch():
    from ragbot.utils.native_inference import NativeInferenceGate

    gate = NativeInferenceGate(max_waiters=1)
    started = asyncio.Event()
    loop = asyncio.get_running_loop()
    release = threading.Event()
    queued = Mock()

    def blocked():
        loop.call_soon_threadsafe(started.set)
        release.wait(5)

    active = asyncio.create_task(gate.run(blocked))
    try:
        await asyncio.wait_for(started.wait(), 2)
        with pytest.raises(TimeoutError):
            await gate.run(queued, timeout=.05)
        queued.assert_not_called()
        assert gate.admitted == 1
    finally:
        release.set()
        await asyncio.wait_for(active, 3)
    assert gate.admitted == 0
