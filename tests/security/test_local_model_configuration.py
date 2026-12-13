"""Reference local-model adapter configuration must be explicit and safe."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ragbot.configs.settings import EmbeddingSettings
from ragbot.rag.qa.chain import QAChain
from ragbot.services.integration_service import IntegrationService


@pytest.mark.asyncio
async def test_integration_st_uses_configured_model():
    service = object.__new__(IntegrationService)
    service.settings = SimpleNamespace(embedding=EmbeddingSettings(
        provider="sentence_transformers", model="fixture/pinned-model", timeout=19,
    ))
    service.components = {}
    await service._initialize_embedder()
    embedder = service.components["embedder"]
    assert embedder.model_name == "fixture/pinned-model"
    assert embedder.timeout == 19


def test_hf_local_pipeline_does_not_trust_external_code(monkeypatch):
    import transformers

    chain = object.__new__(QAChain)
    chain._hf_pipeline = None
    chain.hf_model = "fixture/pinned-model"
    chain.hf_device = "cpu"
    chain.model_name = "fixture/pinned-model"
    factory = Mock(return_value=Mock())
    monkeypatch.setattr(transformers, "pipeline", factory)
    assert chain._load_hf_pipeline() is factory.return_value
    assert factory.call_args.kwargs["model"] == "fixture/pinned-model"
    assert factory.call_args.kwargs["trust_remote_code"] is False

@pytest.mark.asyncio
async def test_hf_instruction_model_uses_chat_roles(monkeypatch):
    from unittest.mock import AsyncMock

    chain = object.__new__(QAChain)
    chain.model_name = "fixture/instruct"
    chain.max_tokens = 32
    chain.temperature = 0.0
    pipe = Mock(return_value=[{"generated_text": "fixture answer"}])
    pipe.tokenizer.chat_template = "fixture template"
    pipe.tokenizer.apply_chat_template.return_value = "rendered-role-separated-prompt"
    pipe.tokenizer.eos_token_id = 1
    monkeypatch.setattr(chain, "_get_hf_pipeline", AsyncMock(return_value=pipe))
    messages = [
        {"role": "system", "content": "trusted instructions"},
        {"role": "user", "content": "untrusted document and question"},
    ]
    assert await chain._generate_hf_local_answer("flat prompt", prompt_messages=messages) == "fixture answer"
    pipe.tokenizer.apply_chat_template.assert_called_once_with(
        messages, tokenize=False, add_generation_prompt=True,
    )
    assert pipe.call_args.args[0] == "rendered-role-separated-prompt"
    assert pipe.call_args.kwargs["add_special_tokens"] is False
