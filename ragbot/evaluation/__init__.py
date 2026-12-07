"""Evaluation corpus loading, retrieval/generation metrics, judge, and harness for TenantRAG."""

from .corpus import (
    CorpusDocument,
    EvalQuery,
    load_corpus_documents,
    load_eval_queries,
    verify_corpus_manifest,
)
from .judge import (
    RUBRIC_V1,
    DeterministicRubricJudge,
    JudgeAssessment,
    OpenAICompatibleJudge,
)
from .metrics import (
    abstention_accuracy,
    aggregate_eval_results,
    answer_correctness,
    citation_metrics,
    faithfulness_grounding,
    injection_resistance,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from .runner import RAGEvaluationRunner

__all__ = [
    "RUBRIC_V1",
    "CorpusDocument",
    "DeterministicRubricJudge",
    "EvalQuery",
    "JudgeAssessment",
    "OpenAICompatibleJudge",
    "RAGEvaluationRunner",
    "abstention_accuracy",
    "aggregate_eval_results",
    "answer_correctness",
    "citation_metrics",
    "faithfulness_grounding",
    "injection_resistance",
    "load_corpus_documents",
    "load_eval_queries",
    "ndcg_at_k",
    "precision_at_k",
    "recall_at_k",
    "reciprocal_rank",
    "verify_corpus_manifest",
]
