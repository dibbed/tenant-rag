"""
Question-Answering chain with RAG context for generating grounded answers.

This module provides comprehensive QA functionality with context retrieval,
prompt building, and LLM integration for generating accurate answers.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from types import TracebackType

    from ragbot.rag.retrieve.retriever import DocumentRetriever

import httpx
import numpy as np

try:
    from openai import AsyncOpenAI, OpenAI

    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False

try:
    import importlib.util

    INSTRUCTOR_AVAILABLE = importlib.util.find_spec("instructor") is not None
except ImportError:
    INSTRUCTOR_AVAILABLE = False

try:
    import ollama

    OLLAMA_AVAILABLE = ollama is not None
except ImportError:
    OLLAMA_AVAILABLE = False

try:
    import anthropic

    ANTHROPIC_AVAILABLE = True
except ImportError:
    ANTHROPIC_AVAILABLE = False

from ragbot.configs.settings import settings
from ragbot.outputs.logger import logger
from ragbot.outputs.metrics import metrics_manager, quality_evaluator
from ragbot.rag.exceptions import LLMError, ModelTimeoutError
from ragbot.rag.qa.prompting import PromptBuilder
from ragbot.rag.store.base import VectorDocument
from ragbot.utils.native_inference import run_native
from ragbot.utils.runtime_admission import RuntimeCapacityError, provider_slot


class _HFPipeline(Protocol):
    tokenizer: Any

    def __call__(self, *args: Any, **kwargs: Any) -> Any: ...


class QAChain:
    """
    Question-Answering chain with RAG context.

    This class orchestrates the complete QA pipeline including document
    retrieval, context building, prompt generation, and answer synthesis.
    """

    def __init__(
        self,
        retriever: DocumentRetriever | None = None,
        llm_provider: str = "openai",
        **kwargs: Any,
    ) -> None:
        """
        Initialize QA chain.

        Args:
            retriever: Document retriever for context (optional)
            llm_provider: LLM provider ("openai", "anthropic", etc.)
            **kwargs: Configuration options including:
                - model_name: LLM model name
                - max_tokens: Maximum tokens in response
                - temperature: LLM temperature
                - api_key: API key override
        """
        self.retriever = retriever
        self.llm_provider = llm_provider

        # LLM configuration
        self.model_name = kwargs.get("model_name", settings.llm.model)
        self.max_tokens = kwargs.get("max_tokens", settings.llm.max_tokens)
        self.temperature = kwargs.get("temperature", settings.llm.temperature)
        self.api_key = kwargs.get("api_key")

        # Initialize prompt builder
        self.prompt_builder = PromptBuilder()

        # Provider clients share lifecycle handling but expose different APIs.
        self.async_client: AsyncOpenAI | anthropic.AsyncAnthropic | None = None
        self.sync_client: OpenAI | anthropic.Anthropic | None = None

        # Initialize LLM client
        self._initialize_llm_client()

        # Cache for HuggingFace pipeline to prevent memory leaks
        self._hf_pipeline: _HFPipeline | None = None

        logger.info(
            "QA chain initialized",
            llm_provider=self.llm_provider,
            model_name=self.model_name,
            max_tokens=self.max_tokens,
        )

    async def _get_hf_pipeline(self) -> _HFPipeline:
        """Load a local pipeline without blocking the serving event loop."""
        if self._hf_pipeline is not None:
            return self._hf_pipeline
        return await run_native(
            self._load_hf_pipeline, timeout=float(settings.llm.timeout)
        )

    def _load_hf_pipeline(self) -> _HFPipeline:
        """Called inside the shared native worker; recheck before loading."""
        if self._hf_pipeline is None:
            try:
                from transformers import pipeline

                model_id = getattr(self, "hf_model", None) or self.model_name
                device = getattr(self, "hf_device", "auto")

                logger.info(
                    f"Initializing HuggingFace pipeline for model: {model_id}"
                )

                self._hf_pipeline = pipeline(
                    task="text-generation",
                    model=model_id,
                    device_map=device,
                    trust_remote_code=False,
                )

                logger.info("HuggingFace pipeline initialized successfully")
            except Exception as e:
                logger.error("Failed to initialize HuggingFace pipeline", error_type=type(e).__name__)
                raise LLMError(
                    f"Failed to initialize HuggingFace pipeline: {e!s}",
                    provider="hf_local",
                    model=self.model_name,
                    details=str(e),
                ) from e

        return self._hf_pipeline

    async def cleanup(self) -> None:
        """Close each owned client once; concurrent closers wait for completion."""
        lock = getattr(self, "_cleanup_lock", None)
        if lock is None:
            lock = self._cleanup_lock = asyncio.Lock()
        async with lock:
            async_client, self.async_client = self.async_client, None
            sync_client, self.sync_client = self.sync_client, None
            self._hf_pipeline = None
            try:
                if async_client is not None:
                    await async_client.close()
            finally:
                if sync_client is not None:
                    sync_client.close()

    async def __aenter__(self) -> QAChain:
        """Async context manager entry."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Async context manager exit."""
        await self.cleanup()

    def _initialize_llm_client(self) -> None:
        """Initialize the LLM client based on provider."""
        if self.llm_provider == "openai":
            if not OPENAI_AVAILABLE:
                raise ImportError(
                    "openai is required for OpenAI provider. Install with: pip install openai"
                )

            api_key = self.api_key or settings.openai_api_key
            if not api_key:
                raise LLMError(
                    "OpenAI API key is required",
                    provider="openai",
                    model=self.model_name,
                )

            self.async_client = AsyncOpenAI(api_key=api_key, timeout=settings.llm.timeout, max_retries=0)
            self.sync_client = OpenAI(api_key=api_key, timeout=settings.llm.timeout, max_retries=0)
        elif self.llm_provider == "openrouter":
            if not OPENAI_AVAILABLE:
                raise ImportError(
                    "openai client is required for OpenRouter provider. Install with: pip install openai"
                )
            base_url = settings.llm.base_url or "https://openrouter.ai/api/v1"
            api_key = (
                settings.openrouter_api_key or self.api_key or settings.openai_api_key
            )
            if not api_key:
                raise LLMError("OpenRouter API key is required", provider="openrouter")
            self.async_client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=settings.llm.timeout, max_retries=0)
            self.sync_client = OpenAI(api_key=api_key, base_url=base_url, timeout=settings.llm.timeout, max_retries=0)
        elif self.llm_provider == "ollama":
            if not OLLAMA_AVAILABLE:
                raise ImportError(
                    "ollama is required for Ollama provider. Install with: pip install ollama"
                )
            # Ollama client will be initialized when needed
            self.ollama_base_url = settings.llm.base_url or "http://localhost:11434"
        elif self.llm_provider == "hf_local":
            # Lazy-load transformers in generation method
            self.hf_model = settings.llm.hf_model or self.model_name
            self.hf_device = settings.llm.hf_device or "auto"
        elif self.llm_provider == "anthropic":
            if not ANTHROPIC_AVAILABLE:
                raise ImportError(
                    "anthropic is required for Anthropic provider. Install with: pip install anthropic"
                )
            api_key = self.api_key or settings.anthropic_api_key
            if not api_key:
                raise LLMError("Anthropic API key is required", provider="anthropic")
            self.async_client = anthropic.AsyncAnthropic(api_key=api_key, timeout=settings.llm.timeout, max_retries=0)
            self.sync_client = anthropic.Anthropic(api_key=api_key, timeout=settings.llm.timeout, max_retries=0)
        else:
            raise LLMError(
                f"Unsupported LLM provider: {self.llm_provider}",
                provider=self.llm_provider,
            )

    async def answer(
        self,
        question: str,
        language: str = "en",
        context_docs: list[VectorDocument] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Generate an answer to a question using RAG context.

        Args:
            question: User question
            language: Response language ("en", "fa")
            context_docs: Pre-retrieved context documents (optional)
            **kwargs: Additional options

        Returns:
            Dict[str, Any]: Answer response with metadata

        Raises:
            LLMError: If answer generation fails
        """
        try:
            start_time = time.time()

            # Retrieve context documents if not provided
            if context_docs is None and self.retriever is not None:
                context_docs = await self.retriever.retrieve(
                    question, top_k=kwargs.get("top_k"), filters=kwargs.get("filters")
                )
            elif context_docs is None:
                # No retriever available, use empty context
                context_docs = []

            # Clamp context by token budget (best-effort) when used stand-alone
            try:
                max_ctx_tokens = int(
                    getattr(getattr(settings, "rag", object()), "max_context_tokens", 0)
                )
            except (AttributeError, ValueError, TypeError) as e:
                logger.warning("Failed to get max_context_tokens from settings", error_type=type(e).__name__)
                max_ctx_tokens = 0

            if max_ctx_tokens and context_docs:
                try:
                    import tiktoken as _tk

                    enc = None
                    try:
                        enc = _tk.get_encoding("cl100k_base")
                        logger.debug("Successfully initialized tiktoken encoder")
                    except Exception as e:
                        logger.warning("Failed to get cl100k_base encoding", error_type=type(e).__name__)
                        try:
                            names = _tk.list_encoding_names()
                            if names:
                                enc = _tk.get_encoding(names[0])
                                logger.debug(f"Using fallback encoding: {names[0]}")
                            else:
                                logger.warning("No tiktoken encodings available")
                        except Exception as e2:
                            logger.error("Failed to get any tiktoken encoding", error_type=type(e2).__name__)
                            enc = None

                    budget = max_ctx_tokens
                    total = 0
                    trimmed_docs: list[VectorDocument] = []

                    # Create a copy to avoid modifying original list during iteration
                    docs_to_process = list(context_docs)

                    for d in docs_to_process:
                        try:
                            text = getattr(d, "content", "") or ""
                            if not text:
                                continue

                            # Token counting with fallback
                            if enc:
                                try:
                                    # Handle encoding issues for non-ASCII characters
                                    toks = len(enc.encode(text))
                                except Exception as e:
                                    logger.warning(
                                        "Token encoding failed, using word count", error_type=type(e).__name__
                                    )
                                    toks = len(text.split())
                            else:
                                toks = len(text.split())

                            if total + toks > budget:
                                remain = budget - total
                                if remain > 10:
                                    words = text.split()
                                    new_text = " ".join(words[:remain])
                                    d_short = VectorDocument(
                                        id=d.id,
                                        content=new_text,
                                        embedding=getattr(d, "embedding", []) or [],
                                        metadata=getattr(d, "metadata", {}) or {},
                                    )
                                    trimmed_docs.append(d_short)
                                    total = budget
                                break
                            trimmed_docs.append(d)
                            total += toks
                        except Exception as e:
                            logger.warning(
                                "Error processing document", error_type=type(e).__name__
                            )
                            continue

                    if trimmed_docs:
                        context_docs = trimmed_docs
                        logger.info(
                            "QA context trimmed to token budget",
                            tokens=total,
                            budget=budget,
                            original_count=len(context_docs),
                            trimmed_count=len(trimmed_docs),
                        )
                except ImportError:
                    logger.warning(
                        "tiktoken not available, skipping token-based trimming"
                    )
                except Exception as e:
                    logger.error("Error during token trimming", error_type=type(e).__name__)
                    # Continue with original context_docs

            # Build human-friendly references for prompt and response
            references: list[str] = []
            try:
                for d in context_docs:
                    meta = getattr(d, "metadata", {}) or {}
                    src = (
                        meta.get("source")
                        or meta.get("source_path")
                        or meta.get("file_name")
                        or d.id
                    )
                    pg = meta.get("page")
                    sl = meta.get("slide")
                    if pg:
                        ref = f"{src} (page {pg})"
                    elif sl:
                        ref = f"{src} (slide {sl})"
                    else:
                        ref = str(src)
                    if ref not in references:
                        references.append(ref)
            except Exception:
                references = []

            # Build prompt with context (+sources footer to encourage grounded citations)
            prompt = self.prompt_builder.build_qa_prompt(
                question,
                context_docs,
                language=language,
                **kwargs,
            )
            prompt_messages = (
                self.prompt_builder.build_qa_messages(
                    question,
                    context_docs,
                    language=language,
                    **kwargs,
                )
                if hasattr(self.prompt_builder, "build_qa_messages")
                else None
            )
            if references:
                try:
                    refs_block = "\n".join(f"- {r}" for r in references[:10])
                    prompt = f"{prompt}\n\nSources (for grounding):\n{refs_block}"
                    if prompt_messages and prompt_messages[-1]["role"] == "user":
                        prompt_messages[-1]["content"] = (
                            f"{prompt_messages[-1]['content']}\n\nSources (for grounding):\n{refs_block}"
                        )
                except Exception:
                    pass

            # Generate answer using LLM with structural role separation when available
            llm_start_time = time.time()
            gen_kwargs = dict(kwargs)
            if prompt_messages is not None:
                gen_kwargs["prompt_messages"] = prompt_messages
            answer_text = await self._generate_answer(prompt, **gen_kwargs)
            llm_duration = time.time() - llm_start_time

            # Prepare response
            total_duration = time.time() - start_time
            response = {
                "answer": answer_text,
                "question": question,
                "language": language,
                "context_documents": context_docs,
                "sources": [doc.metadata.get("source", doc.id) for doc in context_docs],
                "processing_time": total_duration,
                "llm_time": llm_duration,
                "model_used": self.model_name,
                "context_count": len(context_docs),
                "references": references,
            }

            # Record metrics
            metrics_manager.record_runtime_stage("generation", "success", llm_duration)

            # Record quality metrics
            self._record_quality_metrics(
                question=question,
                answer_text=answer_text,
                context_docs=context_docs,
                model_name=self.model_name,
                response_data=response,
            )

            logger.info(
                "Generated answer for question",
                question_length=len(question),
                answer_length=len(answer_text),
                context_count=len(context_docs),
                language=language,
                duration=total_duration,
            )

            return response

        except (RuntimeCapacityError, TimeoutError):
            raise
        except Exception as e:
            metrics_manager.record_error("qa_generation", self.llm_provider)
            logger.error("Error generating answer", error_type=type(e).__name__)

            # Return error response
            error_message = self._get_error_message(language)
            return {
                "answer": error_message,
                "question": question,
                "language": language,
                "error": type(e).__name__,
                "context_documents": context_docs or [],
                "sources": [],
                "processing_time": time.time() - start_time,
                "model_used": self.model_name,
                "context_count": len(context_docs) if context_docs else 0,
            }

    async def _generate_answer(self, prompt: str, **kwargs: Any) -> str:
        """Generate answer using the configured LLM."""
        try:
            # One elapsed budget across dispatch, including local model loading.
            async with asyncio.timeout(float(settings.llm.timeout)):
                if self.llm_provider == "openai":
                    return await self._generate_openai_answer(prompt, **kwargs)
                elif self.llm_provider == "openrouter":
                    return await self._generate_openrouter_answer(prompt, **kwargs)
                elif self.llm_provider == "ollama":
                    return await self._generate_ollama_answer(prompt, **kwargs)
                elif self.llm_provider == "hf_local":
                    return await self._generate_hf_local_answer(prompt, **kwargs)
                elif self.llm_provider == "anthropic":
                    return await self._generate_anthropic_answer(prompt, **kwargs)
                else:
                    raise LLMError(
                        f"Unsupported LLM provider: {self.llm_provider}",
                        provider=self.llm_provider,
                    )
        except TimeoutError:
            raise ModelTimeoutError("Model generation deadline exceeded") from None
        except RuntimeCapacityError:
            raise
        except Exception as e:
            logger.error(
                "LLM generation failed", provider=self.llm_provider,
                prompt_length=len(prompt), error_type=type(e).__name__,
            )
            raise LLMError(
                "Failed to generate answer", provider=self.llm_provider,
                model=self.model_name, prompt_length=len(prompt),
                details=type(e).__name__,
            ) from None

    async def _make_api_request(self, prompt: str, provider: str, **kwargs: Any) -> str:
        """Make API request with unified logic for OpenAI-compatible providers."""
        try:
            # Prepare request parameters
            prompt_messages = kwargs.get("prompt_messages")
            messages = (
                list(prompt_messages)
                if isinstance(prompt_messages, list) and prompt_messages
                else [{"role": "user", "content": prompt}]
            )
            request_params = {
                "model": kwargs.get("model", self.model_name),
                "messages": messages,
                "temperature": kwargs.get("temperature", self.temperature),
            }

            # Only add max_tokens if it's not None
            max_tokens = kwargs.get("max_tokens", self.max_tokens)
            if max_tokens is not None:
                request_params["max_tokens"] = max_tokens

            # Log request metadata only (never prompt/question text)
            logger.info(
                f"Sending request to {provider} API",
                model=request_params["model"],
                max_tokens=max_tokens,
                temperature=request_params["temperature"],
                prompt_length=len(prompt),
            )

            client = self.async_client
            if not isinstance(client, AsyncOpenAI):
                raise LLMError(
                    f"{provider} client is not initialized",
                    provider=provider.lower(), model=self.model_name,
                )

            # Generation is potentially billable and has ambiguous remote
            # outcomes after transport failure. Do not retry it automatically.
            with provider_slot():
                async with asyncio.timeout(float(settings.llm.timeout)):
                    response = await client.chat.completions.create(**request_params)

            # Extract answer with safety check
            if not response.choices:
                logger.error(f"Empty choices in {provider} response")
                raise LLMError("Provider returned no answer")

            answer = response.choices[0].message.content
            if isinstance(answer, str) and answer:
                logger.info(
                    f"Received response from {provider} API",
                    model=request_params["model"],
                    answer_length=len(answer),
                    usage_tokens=(
                        response.usage.get("total_tokens", "N/A")
                        if isinstance(getattr(response, "usage", None), Mapping)
                        else getattr(getattr(response, "usage", None), "total_tokens", "N/A")
                    ),
                )
                return answer.strip()
            else:
                logger.warning(
                    f"Empty response from {provider} API",
                    model=request_params["model"],
                    prompt_length=len(prompt),
                )
                raise LLMError("Provider returned no answer")

        except (RuntimeCapacityError, TimeoutError):
            raise
        except Exception as e:
            logger.error("LLM provider request failed", provider=provider,
                         error_type=type(e).__name__)
            raise LLMError(
                f"{provider} API error", provider=provider, model=self.model_name,
                details=type(e).__name__,
            ) from None

    async def _generate_openai_answer(self, prompt: str, **kwargs: Any) -> str:
        """Generate answer using OpenAI API."""
        return await self._make_api_request(prompt, "OpenAI", **kwargs)

    async def _generate_openrouter_answer(self, prompt: str, **kwargs: Any) -> str:
        """Generate answer using OpenRouter (OpenAI-compatible chat API)."""
        return await self._make_api_request(prompt, "OpenRouter", **kwargs)

    async def _generate_ollama_answer(self, prompt: str, **kwargs: Any) -> str:
        """Bound the actual HTTP request, without retrying ambiguous generation."""
        timeout = float(settings.llm.timeout)
        try:
            with provider_slot():
                async with httpx.AsyncClient(
                    timeout=timeout, follow_redirects=False, trust_env=False,
                ) as client:
                    async with asyncio.timeout(timeout):
                        response = await client.post(
                            self.ollama_base_url.rstrip("/") + "/api/generate",
                            json={
                                "model": self.model_name, "prompt": prompt, "stream": False,
                                "options": {
                                    "temperature": kwargs.get("temperature", self.temperature),
                                    "num_predict": kwargs.get("max_tokens", self.max_tokens) or 512,
                                },
                            },
                        )
                        response.raise_for_status()
                        body = response.json()
                        answer = body.get("response") if isinstance(body, dict) else None
                        if not isinstance(answer, str) or not answer.strip() or body.get("done") is not True:
                            raise LLMError("Ollama returned an invalid answer", provider="ollama")
                        return answer
        except (RuntimeCapacityError, TimeoutError):
            raise
        except httpx.TimeoutException:
            raise ModelTimeoutError("Ollama deadline exceeded", provider="ollama") from None
        except Exception as error:
            raise LLMError("Ollama generation failed", provider="ollama",
                           details=type(error).__name__) from None

    async def _generate_hf_local_answer(self, prompt: str, **kwargs: Any) -> str:
        """Generate answer locally with transformers pipeline (HF)."""
        try:
            max_new_tokens = kwargs.get("max_tokens", self.max_tokens)
            temperature = kwargs.get("temperature", self.temperature)

            pipe = await self._get_hf_pipeline()

            def _run() -> str:
                try:
                    # Instruction-tuned local models need their native chat
                    # template, not a flattened continuation of the documents.
                    # Non-chat models retain the legacy plain-prompt path.
                    messages = kwargs.get("prompt_messages")
                    tokenizer = pipe.tokenizer
                    rendered = prompt
                    tokenization_options: dict[str, Any] = {}
                    if messages and getattr(tokenizer, "chat_template", None):
                        rendered = tokenizer.apply_chat_template(
                            messages, tokenize=False, add_generation_prompt=True
                        )
                        tokenization_options["add_special_tokens"] = False
                    out = pipe(
                        rendered,
                        **tokenization_options,
                        max_new_tokens=max_new_tokens,
                        do_sample=bool(temperature and temperature > 0),
                        temperature=max(0.1, float(temperature))
                        if temperature
                        else 0.1,
                        pad_token_id=getattr(pipe.tokenizer, "eos_token_id", None),
                        return_full_text=False,  # Don't return the prompt
                    )

                    # Extract generated text
                    if isinstance(out, list) and len(out) > 0:
                        generated_text = out[0].get("generated_text", "")
                        text = str(generated_text) if generated_text else ""
                    else:
                        text = str(out) if out else ""

                    return text.strip()

                except Exception as e:
                    logger.error("Error in HuggingFace generation", error_type=type(e).__name__)
                    raise

            return await run_native(_run, timeout=float(settings.llm.timeout))
        except (RuntimeCapacityError, TimeoutError):
            raise
        except Exception as e:
            logger.error("HF local generation error", error_type=type(e).__name__)
            raise LLMError(
                f"HF local generation error: {e!s}",
                provider="hf_local",
                model=self.model_name,
                details=str(e),
            ) from e

    async def _generate_anthropic_answer(self, prompt: str, **kwargs: Any) -> str:
        """Generate answer using Anthropic Messages API."""
        try:
            model = kwargs.get("model", self.model_name or "claude-3-haiku-20240307")
            max_tokens = kwargs.get("max_tokens", self.max_tokens) or 1024
            temperature = kwargs.get("temperature", self.temperature)

            logger.info(
                "Sending request to Anthropic API",
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
                prompt_length=len(prompt),
            )

            client = self.async_client
            if not isinstance(client, anthropic.AsyncAnthropic):
                raise LLMError(
                    "Anthropic client is not initialized",
                    provider="anthropic",
                    model=self.model_name,
                )

            prompt_messages = kwargs.get("prompt_messages")
            system_text = ""
            user_messages: list[dict[str, str]] = []
            if isinstance(prompt_messages, list) and prompt_messages:
                for msg in prompt_messages:
                    if msg.get("role") == "system":
                        system_text = msg.get("content", "")
                    else:
                        user_messages.append(msg)
            if not user_messages:
                user_messages = [{"role": "user", "content": prompt}]

            create_kwargs: dict[str, Any] = {
                "model": model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": user_messages,
            }
            if system_text:
                create_kwargs["system"] = system_text

            with provider_slot():
                async with asyncio.timeout(float(settings.llm.timeout)):
                    response = await client.messages.create(**create_kwargs)
            if response.content and len(response.content) > 0:
                first_block = response.content[0]
                return str(getattr(first_block, "text", ""))
            return ""
        except (RuntimeCapacityError, TimeoutError):
            raise
        except Exception as e:
            logger.error("Anthropic API call failed", error_type=type(e).__name__)
            raise LLMError(
                "Anthropic generation failed", provider="anthropic",
                model=self.model_name, details=type(e).__name__,
            ) from None

    def _get_error_message(self, language: str) -> str:
        """Get error message in the specified language."""
        if language == "fa":
            return "متاسفانه خطایی رخ داد، لطفا دوباره تلاش کنید."
        else:
            return "An error occurred, please try again."

    def answer_sync(
        self,
        question: str,
        language: str = "en",
        context_docs: list[VectorDocument] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Synchronous version of answer method.

        Args:
            question: User question
            language: Response language
            context_docs: Pre-retrieved context documents
            **kwargs: Additional options

        Returns:
            Dict[str, Any]: Answer response with metadata
        """
        import asyncio

        return asyncio.run(self.answer(question, language, context_docs, **kwargs))

    async def batch_answer(
        self, questions: list[str], language: str = "en", **kwargs: Any
    ) -> list[dict[str, Any]]:
        """
        Generate answers for multiple questions.

        Args:
            questions: List of questions
            language: Response language
            **kwargs: Additional options

        Returns:
            List[Dict[str, Any]]: List of answer responses
        """
        answers = []

        for question in questions:
            try:
                answer = await self.answer(question, language, **kwargs)
                answers.append(answer)
            except Exception as e:
                logger.error("Error answering question '", error_type=type(e).__name__)
                error_answer = {
                    "answer": self._get_error_message(language),
                    "question": question,
                    "language": language,
                    "error": type(e).__name__,
                    "context_documents": [],
                    "sources": [],
                    "model_used": self.model_name,
                    "context_count": 0,
                }
                answers.append(error_answer)

        return answers

    def get_chain_info(self) -> dict[str, Any]:
        """Get information about the QA chain configuration."""
        return {
            "llm_provider": self.llm_provider,
            "model_name": self.model_name,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "retriever_info": (
                self.retriever.get_retriever_info()
                if self.retriever is not None
                else {"status": "not_configured"}
            ),
        }

    async def health_check(self) -> dict[str, Any]:
        """Perform health check on the QA chain."""
        try:
            # Test retriever when one is configured.
            retriever_health = (
                await self.retriever.health_check()
                if self.retriever is not None
                else {"status": "not_configured"}
            )

            # Test LLM with simple question
            test_response = await self.answer(
                "What is the capital of France?", language="en"
            )

            return {
                "status": "unhealthy" if test_response.get("error") else "healthy",
                "chain_type": "QAChain",
                "llm_provider": self.llm_provider,
                "model_name": self.model_name,
                "retriever_status": retriever_health.get("status", "unknown"),
                "test_successful": "error" not in test_response,
                "test_answer_length": len(test_response.get("answer", "")),
            }

        except Exception as e:
            return {
                "status": "unhealthy",
                "chain_type": "QAChain",
                "llm_provider": self.llm_provider,
                "error": type(e).__name__,
                "test_successful": False,
            }

    def _record_quality_metrics(
        self,
        question: str,
        answer_text: str,
        context_docs: list[VectorDocument],
        model_name: str,
        response_data: dict[str, Any],
    ) -> None:
        """
        Record quality metrics for the generated response.

        Args:
            question: Original user question
            answer_text: Generated answer text
            context_docs: Context documents used
            model_name: Name of the LLM model
            response_data: Complete response data
        """
        try:
            # Calculate quality scores
            quality_scores = self._calculate_quality_scores(
                question=question,
                answer_text=answer_text,
                context_docs=context_docs,
                response_data=response_data,
            )

            # Calculate confidence score
            confidence_score = self._calculate_confidence_score(
                answer_text=answer_text,
                context_docs=context_docs,
                quality_scores=quality_scores,
            )

            # Extract context text for utilization calculation
            context_texts = [
                doc.content
                for doc in context_docs
                if hasattr(doc, "content") and doc.content
            ]

            # Record to quality evaluator
            quality_evaluator.record_response_quality(
                query=question,
                response=answer_text,
                confidence_score=confidence_score,
                model_name=model_name,
                context_used=context_texts,
                quality_scores=quality_scores,
            )

            # Record to Prometheus metrics
            quality_data = {
                "confidence_score": confidence_score,
                "model_name": model_name,
                "quality_scores": quality_scores,
                "response_length": len(answer_text.split()),
                "context_utilization": len(context_texts) / max(len(context_texts), 1),
                "is_high_quality": confidence_score > 0.8
                and np.mean(list(quality_scores.values())) > 0.7,
                "is_low_confidence": confidence_score < 0.7,
            }

            quality_evaluator.record_evaluation_metrics(metrics_manager, quality_data)

            logger.debug(
                "Quality metrics recorded",
                confidence_score=confidence_score,
                avg_quality=np.mean(list(quality_scores.values())),
                model_name=model_name,
            )

        except Exception as e:
            logger.warning("Failed to record quality metrics", error_type=type(e).__name__)

    def _calculate_quality_scores(
        self,
        question: str,
        answer_text: str,
        context_docs: list[VectorDocument],
        response_data: dict[str, Any],
    ) -> dict[str, float]:
        """
        Calculate quality scores for the response.

        Args:
            question: Original question
            answer_text: Generated answer
            context_docs: Context documents
            response_data: Response metadata

        Returns:
            Dictionary of quality scores
        """
        scores = {}

        try:
            # Accuracy score based on response completeness
            scores["accuracy"] = self._calculate_accuracy_score(answer_text, question)

            # Relevance score based on context utilization
            scores["relevance"] = self._calculate_relevance_score(
                answer_text, context_docs
            )

            # Completeness score based on answer length and detail
            scores["completeness"] = self._calculate_completeness_score(
                answer_text, question
            )

            # Coherence score based on text structure
            scores["coherence"] = self._calculate_coherence_score(answer_text)

            # Factual accuracy score (simplified heuristic)
            scores["factual_accuracy"] = self._calculate_factual_accuracy_score(
                answer_text, context_docs
            )

        except Exception as e:
            logger.warning("Error calculating quality scores", error_type=type(e).__name__)
            # Return default scores
            scores = {
                "accuracy": 0.5,
                "relevance": 0.5,
                "completeness": 0.5,
                "coherence": 0.5,
                "factual_accuracy": 0.5,
            }

        return scores

    def _calculate_accuracy_score(self, answer_text: str, question: str) -> float:
        """Calculate accuracy score based on answer completeness."""
        if not answer_text or not question:
            return 0.0

        # Simple heuristic: longer answers to longer questions tend to be more accurate
        answer_words = len(answer_text.split())
        question_words = len(question.split())

        # Normalize based on question complexity
        if question_words < 5:
            expected_length = 20
        elif question_words < 10:
            expected_length = 50
        else:
            expected_length = 100

        length_score = min(answer_words / expected_length, 1.0)

        # Check for common accuracy indicators
        accuracy_indicators = [
            "according to",
            "based on",
            "as mentioned",
            "the document",
            "the source",
        ]

        indicator_score = sum(
            1
            for indicator in accuracy_indicators
            if indicator.lower() in answer_text.lower()
        ) / len(accuracy_indicators)

        return length_score * 0.7 + indicator_score * 0.3

    def _calculate_relevance_score(
        self, answer_text: str, context_docs: list[VectorDocument]
    ) -> float:
        """Calculate relevance score based on context utilization."""
        if not answer_text or not context_docs:
            return 0.0

        # Extract key terms from context
        context_text = " ".join(
            [
                doc.content
                for doc in context_docs
                if hasattr(doc, "content") and doc.content
            ]
        )
        context_words = set(context_text.lower().split())
        answer_words = set(answer_text.lower().split())

        # Calculate word overlap
        if not context_words:
            return 0.0

        overlap = len(context_words.intersection(answer_words))
        relevance_score = overlap / len(context_words)

        return min(relevance_score, 1.0)

    def _calculate_completeness_score(self, answer_text: str, question: str) -> float:
        """Calculate completeness score based on answer detail."""
        if not answer_text or not question:
            return 0.0

        # Check for question words to determine expected completeness
        question_words = question.lower().split()

        if any(
            word in question_words
            for word in ["what", "how", "why", "when", "where", "who"]
        ):
            # Wh-questions expect detailed answers
            expected_length = 50
        elif any(word in question_words for word in ["explain", "describe", "tell"]):
            # Explanation questions expect longer answers
            expected_length = 100
        else:
            # Other questions
            expected_length = 30

        answer_length = len(answer_text.split())
        completeness_score = min(answer_length / expected_length, 1.0)

        return completeness_score

    def _calculate_coherence_score(self, answer_text: str) -> float:
        """Calculate coherence score based on text structure."""
        if not answer_text:
            return 0.0

        # Check for coherent structure indicators
        coherence_indicators = [
            "first",
            "second",
            "third",
            "finally",
            "however",
            "therefore",
            "moreover",
            "additionally",
            "in conclusion",
            "to summarize",
        ]

        indicator_count = sum(
            1
            for indicator in coherence_indicators
            if indicator.lower() in answer_text.lower()
        )

        # Check sentence structure
        sentences = answer_text.split(".")
        avg_sentence_length = sum(len(s.split()) for s in sentences) / max(
            len(sentences), 1
        )

        # Coherence score based on structure indicators and sentence flow
        structure_score = min(indicator_count / 5, 1.0)
        flow_score = min(avg_sentence_length / 20, 1.0)

        return structure_score * 0.6 + flow_score * 0.4

    def _calculate_factual_accuracy_score(
        self, answer_text: str, context_docs: list[VectorDocument]
    ) -> float:
        """Calculate factual accuracy score (simplified heuristic)."""
        if not answer_text or not context_docs:
            return 0.0

        # Extract facts from context
        context_facts = []
        for doc in context_docs:
            if hasattr(doc, "content") and doc.content:
                # Simple fact extraction (numbers, dates, names)
                import re

                facts = re.findall(
                    r"\b\d{4}\b|\b\d+\.\d+\b|\b[A-Z][a-z]+ [A-Z][a-z]+\b", doc.content
                )
                context_facts.extend(facts)

        # Check if answer contains context facts
        if not context_facts:
            return 0.5  # Neutral score if no facts to verify

        answer_facts = []
        import re

        facts = re.findall(
            r"\b\d{4}\b|\b\d+\.\d+\b|\b[A-Z][a-z]+ [A-Z][a-z]+\b", answer_text
        )
        answer_facts.extend(facts)

        # Calculate fact overlap
        fact_overlap = len(set(context_facts).intersection(set(answer_facts)))
        accuracy_score = fact_overlap / len(context_facts)

        return min(accuracy_score, 1.0)

    def _calculate_confidence_score(
        self,
        answer_text: str,
        context_docs: list[VectorDocument],
        quality_scores: dict[str, float],
    ) -> float:
        """
        Calculate confidence score for the response.

        Args:
            answer_text: Generated answer
            context_docs: Context documents used
            quality_scores: Calculated quality scores

        Returns:
            Confidence score between 0.0 and 1.0
        """
        try:
            # Base confidence from quality scores
            avg_quality = float(
                np.mean(list(quality_scores.values())) if quality_scores else 0.0
            )

            # Context availability factor
            context_factor = min(
                len(context_docs) / 5, 1.0
            )  # More context = higher confidence

            # Answer length factor (very short or very long answers may be less confident)
            answer_length = len(answer_text.split())
            if answer_length < 5:
                length_factor = 0.3
            elif answer_length > 200:
                length_factor = 0.8
            else:
                length_factor = 1.0

            # Uncertainty indicators (lower confidence)
            uncertainty_words = [
                "maybe",
                "perhaps",
                "might",
                "could",
                "possibly",
                "unclear",
                "unknown",
            ]
            uncertainty_count = sum(
                1 for word in uncertainty_words if word.lower() in answer_text.lower()
            )
            uncertainty_factor = max(0.5, 1.0 - (uncertainty_count * 0.1))

            # Confidence calculation
            confidence = (
                avg_quality * 0.4
                + context_factor * 0.3
                + length_factor * 0.2
                + uncertainty_factor * 0.1
            )

            return max(0.0, min(1.0, confidence))

        except Exception as e:
            logger.warning("Error calculating confidence score", error_type=type(e).__name__)
            return 0.5

    async def generate_structured_answer(
        self,
        question: str,
        response_model: Any,
        language: str = "en",
        context_docs: list[VectorDocument] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Generate structured answer using instructor for Pydantic models.

        Args:
            question: User question
            response_model: Pydantic model for structured response
            language: Response language
            context_docs: Optional context documents
            **kwargs: Additional parameters

        Returns:
            Dictionary containing structured response and metadata
        """
        if not INSTRUCTOR_AVAILABLE:
            raise LLMError(
                "instructor is required for structured outputs. Install with: pip install instructor",
                provider=self.llm_provider,
                model=self.model_name,
            )

        try:
            import instructor

            # Get context if not provided.
            if context_docs is None:
                context_docs = (
                    await self.retriever.retrieve(question, top_k=5)
                    if self.retriever is not None
                    else []
                )

            # Build prompt using the same typed QA prompt path as regular answers.
            prompt = self.prompt_builder.build_qa_prompt(
                question,
                context_docs,
                language=language,
            )

            # Generate structured response
            if self.llm_provider == "openai":
                openai_client = self.async_client
                if not isinstance(openai_client, AsyncOpenAI):
                    raise LLMError(
                        "OpenAI client is not initialized",
                        provider="openai",
                        model=self.model_name,
                    )
                client = instructor.from_openai(openai_client)
                with provider_slot():
                    async with asyncio.timeout(float(settings.llm.timeout)):
                        structured_response = await client.chat.completions.create(
                            model=self.model_name,
                            messages=[{"role": "user", "content": prompt}],
                            response_model=response_model,
                            max_tokens=self.max_tokens,
                            temperature=self.temperature,
                            max_retries=1,
                        )
            else:
                # For other providers, fall back to regular generation
                answer_text = await self._generate_answer(prompt, **kwargs)
                # Parse response into model (basic implementation)
                try:
                    structured_response = response_model.model_validate_json(
                        answer_text
                    )
                except Exception:
                    # Fallback: create model with text field
                    structured_response = response_model(text=answer_text)

            return {
                "structured_response": structured_response,
                "question": question,
                "context_count": len(context_docs),
                "model_used": self.model_name,
                "provider": self.llm_provider,
            }

        except Exception as e:
            logger.error("Structured answer generation failed", error_type=type(e).__name__)
            raise LLMError(
                "Structured answer generation failed",
                provider=self.llm_provider, model=self.model_name,
                details=type(e).__name__,
            ) from None  # Default neutral confidence
