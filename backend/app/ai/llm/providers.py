"""Build the LangChain chat models from settings and combine them in the configured order.

Provider order (LLM_PROVIDER_ORDER, default "groq,gemini,ollama"):
- groq    needs GROQ_API_KEY    (skipped without it)
- gemini  needs GEMINI_API_KEY  (skipped without it)
- ollama  needs a reachable OLLAMA_BASE_URL (skipped when the server does not answer)

The SDKs' own retries are switched off (max_retries=0): ResilientChatModel does the
retrying, so the "never retry auth errors" rule holds for every provider.
"""

import logging
import time
from collections.abc import Callable
from typing import Literal

import httpx
from langchain_core.language_models import BaseChatModel

from app.ai.errors import AIUnavailable
from app.ai.llm.resilient import ProviderModel, ResilientChatModel
from app.core.config import Settings, get_settings
from app.services.environment.http import RetryPolicy

logger = logging.getLogger(__name__)

# The planned agents (docs/ai.md). Each gets the same provider order.
Role = Literal[
    "context_analyst", "health_knowledge", "advisor", "safety_reviewer", "condition_suggester",
    # Phase 2 agents
    "supervisor", "environment", "research", "activity_planner", "travel", "verifier",
    # Phase 3: the chat answer writer (fast model; daily/trip advice keeps "advisor" = GROQ_MODEL)
    "chat_writer",
]
ROLES: tuple[Role, ...] = (
    "context_analyst", "health_knowledge", "advisor", "safety_reviewer", "condition_suggester",
    "supervisor", "environment", "research", "activity_planner", "travel", "verifier", "chat_writer",
)
# The Phase 2 agent run uses these roles: every agent on the fast model (gpt-oss-20b)
# except the writer ("advisor", GROQ_MODEL = gpt-oss-120b).
AGENT_ROLES: tuple[Role, ...] = ("supervisor", "environment", "research", "activity_planner", "travel", "advisor",
                                 "verifier")
# Always on the fast model, whatever LLM_FAST_ROLES says (Phase 1: one short call per save).
ALWAYS_FAST_ROLES = frozenset({"condition_suggester", "supervisor", "environment", "research", "activity_planner",
                               "travel", "verifier", "chat_writer"})
# The Phase 3 chat run: the Phase 2 roles plus the chat answer writer.
CHAT_ROLES: tuple[Role, ...] = (*AGENT_ROLES, "chat_writer")

# The Safety reviewers must be as repeatable as possible.
ROLE_TEMPERATURE: dict[str, float] = {"safety_reviewer": 0.0, "verifier": 0.0}

OLLAMA_PROBE_TIMEOUT_SECONDS = 1.5
OLLAMA_PROBE_CACHE_SECONDS = 60.0
_ollama_probe_cache: dict[str, tuple[float, bool]] = {}

OllamaProbe = Callable[[str], bool]


def ollama_reachable(base_url: str) -> bool:
    """True when an Ollama server answers GET /api/tags. Cached for a minute."""
    now = time.monotonic()
    cached = _ollama_probe_cache.get(base_url)
    if cached and now - cached[0] < OLLAMA_PROBE_CACHE_SECONDS:
        return cached[1]
    try:
        ok = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=OLLAMA_PROBE_TIMEOUT_SECONDS).status_code == 200
    except httpx.HTTPError:
        ok = False
    _ollama_probe_cache[base_url] = (now, ok)
    return ok


def _temperature(settings: Settings, role: str) -> float:
    return ROLE_TEMPERATURE.get(role, settings.llm_temperature)


def build_provider_model(
    name: str, settings: Settings, role: str, ollama_probe: OllamaProbe = ollama_reachable
) -> tuple[BaseChatModel | None, str, str]:
    """(model or None, model name, skip reason). Imports each SDK only when it is used."""
    temperature = _temperature(settings, role)
    timeout = settings.llm_timeout_seconds
    max_tokens = settings.llm_max_output_tokens
    if name == "groq":
        fast = role in settings.fast_roles or role in ALWAYS_FAST_ROLES
        groq_model = settings.groq_fast_model if fast else settings.groq_model
        if settings.groq_api_key is None:
            return None, groq_model, "no GROQ_API_KEY"
        from langchain_groq import ChatGroq

        # gpt-oss models reason before answering; "low" keeps runs inside Groq's free-tier
        # tokens-per-minute limit (other models do not take the parameter).
        extra = {"reasoning_effort": "low"} if groq_model.startswith("openai/gpt-oss") else {}
        model = ChatGroq(
            model=groq_model, api_key=settings.groq_api_key, temperature=temperature,
            max_tokens=max_tokens, timeout=timeout, max_retries=0, **extra,
        )
        return model, groq_model, ""
    if name == "gemini":
        if settings.gemini_api_key is None:
            return None, settings.gemini_model, "no GEMINI_API_KEY"
        from langchain_google_genai import ChatGoogleGenerativeAI

        model = ChatGoogleGenerativeAI(
            model=settings.gemini_model, google_api_key=settings.gemini_api_key, temperature=temperature,
            max_output_tokens=max_tokens, timeout=timeout, max_retries=0,
        )
        return model, settings.gemini_model, ""
    if name == "ollama":
        if not ollama_probe(settings.ollama_base_url):
            return None, settings.ollama_model, "Ollama not reachable"
        from langchain_ollama import ChatOllama

        model = ChatOllama(
            model=settings.ollama_model, base_url=settings.ollama_base_url, temperature=temperature,
            num_predict=max_tokens, client_kwargs={"timeout": timeout},
        )
        return model, settings.ollama_model, ""
    return None, "", "unknown provider"


def get_chat_model(
    role: Role, settings: Settings | None = None, *, ollama_probe: OllamaProbe = ollama_reachable
) -> ResilientChatModel:
    """The chat model for one agent role, with fallbacks in LLM_PROVIDER_ORDER.

    Raises AIUnavailable when AI is disabled or no provider is usable; callers then
    show the template advice (app.ai.fallback).
    """
    if role not in ROLES:
        raise ValueError(f"unknown AI role: {role}")
    settings = settings or get_settings()
    if not settings.ai_enabled:
        raise AIUnavailable("AI is disabled (AI_ENABLED=false)")
    providers: list[ProviderModel] = []
    skipped: list[str] = []
    for name in settings.llm_providers:
        model, model_name, reason = build_provider_model(name, settings, role, ollama_probe)
        if model is None:
            logger.info("LLM provider %s skipped: %s", name, reason)
            skipped.append(f"{name}: skipped ({reason})")
            continue
        providers.append(ProviderModel(name, model_name, model, model))
    if not providers:
        raise AIUnavailable("no LLM provider is configured or reachable", skipped)
    return ResilientChatModel(
        providers=providers,
        max_retries=settings.llm_max_retries,
        timeout_seconds=settings.llm_timeout_seconds,
        retry_policy=RetryPolicy(attempts=settings.llm_max_retries + 1),
        skipped=skipped,
    )
