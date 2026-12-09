"""ResilientChatModel: one LangChain chat model over several providers.

Tries providers in the configured order. On a timeout, HTTP 429 or 5xx it retries the
same provider with backoff; on anything else (auth, other 4xx, connection refused,
unexpected errors) it moves to the next provider at once. When every provider failed it
raises AIUnavailable, and callers show the template advice.

It is a real BaseChatModel, so LangGraph (A3) can use it directly, including
bind_tools() for the ReAct Context analyst and with_structured_output().
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableConfig
from pydantic import ConfigDict, Field

from app.ai.errors import AIUnavailable
from app.ai.llm.errors import RETRYABLE, bad_request_detail, classify
from app.services.environment.http import RetryPolicy

logger = logging.getLogger(__name__)

PROVIDER_METADATA_KEY = "ecohealth_provider"


@dataclass(frozen=True)
class ProviderModel:
    name: str  # "groq" | "gemini" | "ollama" (or a test name)
    model_name: str
    base: BaseChatModel  # the plain chat model (tools / structured output are bound on this)
    runnable: Runnable  # what is actually invoked (base, or base.bind_tools(...))


# Phase 2: on HTTP 429 the provider's Retry-After header is honoured up to this many seconds
# (Groq's free tier asks to wait several seconds when its tokens-per-minute limit is hit).
RATE_LIMIT_MAX_WAIT_SECONDS = 20.0


def retry_after_seconds(exc: BaseException) -> float | None:
    """Retry-After of a 429 response, if the SDK error carries one."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    try:
        value = float(headers.get("retry-after")) if headers is not None else None
    except (TypeError, ValueError):
        return None
    return min(max(value, 0.0), RATE_LIMIT_MAX_WAIT_SECONDS) if value is not None else None


class ResilientChatModel(BaseChatModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    providers: list[ProviderModel]
    max_retries: int = 2  # retries per provider, transient errors only
    timeout_seconds: float | None = None  # hard limit per attempt (async calls)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    skipped: list[str] = Field(default_factory=list)  # providers left out at build time, with reason
    sync_sleep: Callable[[float], None] = time.sleep
    async_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

    @property
    def _llm_type(self) -> str:
        return "ecohealth-resilient"

    @property
    def provider_names(self) -> list[str]:
        return [p.name for p in self.providers]

    # ---- composition ----

    def only(self, name: str) -> "ResilientChatModel":
        """The same model restricted to one provider (keeps retries and timeouts)."""
        return self.model_copy(update={"providers": [p for p in self.providers if p.name == name], "skipped": []})

    def bind_tools(
        self, tools: Sequence[Any], *, tool_choice: str | None = None, **kwargs: Any
    ) -> "ResilientChatModel":
        bound: list[ProviderModel] = []
        for p in self.providers:
            try:
                runnable = p.base.bind_tools(tools, tool_choice=tool_choice, **kwargs)
            except NotImplementedError:
                logger.info("LLM provider %s: no tool calling, skipped for this call", p.name)
                continue
            bound.append(ProviderModel(p.name, p.model_name, p.base, runnable))
        if not bound:
            raise AIUnavailable("no configured provider supports tool calling")
        return self.model_copy(update={"providers": bound})

    # ---- calls ----

    def _attempts(self) -> int:
        return self.max_retries + 1

    @staticmethod
    def _config(run_manager: Any, provider: ProviderModel) -> RunnableConfig:
        # Callbacks (Langfuse) are NOT passed to the inner provider call: the outer run of
        # this model is the traced generation (same input/output, and the inner message's
        # token usage is returned as-is), so tokens are not counted twice. The provider
        # and model are recorded in the result's response_metadata / llm_output instead.
        return {
            "callbacks": [],
            "tags": [f"provider:{provider.name}"],
            "metadata": {PROVIDER_METADATA_KEY: provider.name, "ecohealth_model": provider.model_name},
        }

    @staticmethod
    def _result(message: Any, provider: ProviderModel) -> ChatResult:
        if not isinstance(message, AIMessage):
            message = AIMessage(content=str(getattr(message, "content", message)))
        message.response_metadata = {
            **(message.response_metadata or {}),
            PROVIDER_METADATA_KEY: provider.name,
            "ecohealth_model": provider.model_name,
        }
        return ChatResult(
            generations=[ChatGeneration(message=message)],
            llm_output={"provider": provider.name, "model": provider.model_name},
        )

    def _on_error(self, provider: ProviderModel, exc: BaseException, attempt: int) -> tuple[bool, str]:
        """(retry?, kind). Logs provider + error kind only: never the message, prompt or key."""
        kind = classify(exc)
        retry = kind in RETRYABLE and attempt < self._attempts()
        if kind in ("bad_request", "tool_use_failed", "json_validate_failed") and (detail := bad_request_detail(exc)):
            logger.warning("LLM provider %s bad request: %s", provider.name, detail)
        logger.warning(
            "LLM provider %s failed: %s (%s)%s",
            provider.name, kind, type(exc).__name__, f", retry {attempt}/{self.max_retries}" if retry else "",
        )
        return retry, kind

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        failures = list(self.skipped)
        extra = {**({"stop": stop} if stop else {}), **kwargs}  # e.g. response_format (Groq json_schema)
        for provider in self.providers:
            for attempt in range(1, self._attempts() + 1):
                try:
                    message = provider.runnable.invoke(messages, config=self._config(run_manager, provider), **extra)
                    return self._result(message, provider)
                except AIUnavailable:
                    raise
                except Exception as exc:  # noqa: BLE001 - every provider error is classified
                    retry, kind = self._on_error(provider, exc, attempt)
                    if not retry:
                        failures.append(f"{provider.name}: {kind}")
                        break
                    wait = retry_after_seconds(exc) if kind == "rate_limit" else None
                    self.sync_sleep(wait if wait is not None else self.retry_policy.delay(attempt))
        raise AIUnavailable("all LLM providers failed", failures)

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        failures = list(self.skipped)
        extra = {**({"stop": stop} if stop else {}), **kwargs}  # e.g. response_format (Groq json_schema)
        last_wait: float | None = None
        for provider in self.providers:
            for attempt in range(1, self._attempts() + 1):
                try:
                    call = provider.runnable.ainvoke(messages, config=self._config(run_manager, provider), **extra)
                    message = await asyncio.wait_for(call, self.timeout_seconds) if self.timeout_seconds else await call
                    return self._result(message, provider)
                except AIUnavailable:
                    raise
                except Exception as exc:  # noqa: BLE001
                    retry, kind = self._on_error(provider, exc, attempt)
                    wait = retry_after_seconds(exc) if kind == "rate_limit" else None
                    if wait is not None:
                        last_wait = wait
                    if not retry:
                        failures.append(f"{provider.name}: {kind}")
                        break
                    await self.async_sleep(wait if wait is not None else self.retry_policy.delay(attempt))
        raise AIUnavailable("all LLM providers failed", failures, retry_after=last_wait)


def provider_of(message: BaseMessage) -> str | None:
    """Which provider produced a message returned by ResilientChatModel."""
    return (message.response_metadata or {}).get(PROVIDER_METADATA_KEY)
