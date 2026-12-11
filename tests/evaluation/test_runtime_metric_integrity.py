"""Unjudged production retrieval must not invent evaluation ground truth."""
from unittest.mock import Mock

import pytest

from ragbot.outputs.metrics import RerankerEvaluator
from ragbot.rag.retrieve import advanced_retriever as advanced
from ragbot.rag.retrieve import reranker as reranking
from ragbot.rag.store.base import VectorDocument


def doc():
    return VectorDocument(id="d", content="synthetic", embedding=[1.0], metadata={})


def test_unjudged_runtime_retrieval_does_not_publish_relevance_metrics(monkeypatch):
    r = advanced.AdvancedRetriever(Mock(), enable_reranking=False, enable_hybrid=False, enable_expansion=False)
    evaluator = Mock()
    manager = Mock(enabled=True)
    manager._metrics = {"query_expansion_timeout_rate": Mock(), "query_expansion_fallback_rate": Mock()}
    monkeypatch.setattr(advanced, "retrieval_evaluator", evaluator, raising=False)
    monkeypatch.setattr(advanced, "metrics_manager", manager)
    r._record_advanced_metrics("synthetic private query", ["q", "q expanded"], [doc()], [doc()], {"stages":{"expansion":"timeout"}}, 0.1)
    assert evaluator.mock_calls == []
    manager._metrics["query_expansion_timeout_rate"].inc.assert_called_once()


def test_runtime_reranker_does_not_invent_scores(monkeypatch):
    r = reranking.CrossEncoderReranker(enable_model_load=False)
    evaluator = Mock()
    monkeypatch.setattr(reranking, "reranker_evaluator", evaluator)
    r._record_reranker_metrics("q", [doc()], [doc()], 0.1, timeout=True)
    assert evaluator.record_reranking_performance.call_args.kwargs["quality_scores"] == []
    assert evaluator.record_evaluation_metrics.call_args.args[1]["quality_scores"] == []


def test_unscored_reranker_operations_do_not_bias_average():
    evaluator = RerankerEvaluator()
    evaluator.record_reranking_performance("test", .1, 1, [0.8])
    evaluator.record_reranking_performance("test", .2, 1, [], timeout=True)
    assert evaluator.calculate_average_quality() == pytest.approx(0.8)


def test_unscored_reranker_operations_do_not_publish_quality_histogram():
    evaluator = RerankerEvaluator()
    manager = Mock(enabled=True)
    manager._metrics = {key:Mock() for key in ("reranker_latency","reranker_latency_by_model","reranker_batch_size","reranker_quality_score","reranker_quality_by_model","reranker_timeout_rate","reranker_fallback_rate","reranker_cache_hit_rate","reranker_throughput")}
    evaluator.record_evaluation_metrics(manager, {"model_name":"test", "latency":.1, "batch_size":1, "quality_scores":[], "avg_quality":0., "timeout":True})
    manager._metrics["reranker_quality_score"].observe.assert_not_called()
    manager._metrics["reranker_quality_by_model"].labels.assert_not_called()
    manager._metrics["reranker_timeout_rate"].inc.assert_called_once()
