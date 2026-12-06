"""Langfuse cloud tracing through its LangChain callback (optional).

On only when LANGFUSE_ENABLED is true AND both Langfuse keys are set. Without keys
nothing is created and no network call is made.

Privacy: traces receive only what the LLM receives (the pseudonymised context from
app/ai/context.py). No user id, member id, name or email is ever set on a trace.
LANGFUSE_CAPTURE_CONTENT=false redacts every input/output, keeping only timings,
model, token counts and tags.
"""

import logging
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.runnables import RunnableConfig

from app.ai.prompts import PROMPT_VERSION
from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

REDACTED = "[redacted: LANGFUSE_CAPTURE_CONTENT=false]"

_client: Any = None  # the Langfuse client, created once when tracing is enabled


def tracing_enabled(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return bool(settings.langfuse_enabled and settings.langfuse_public_key and settings.langfuse_secret_key)


def redact_all(*, data: Any, **_: Any) -> Any:
    """Langfuse mask function used when content capture is off."""
    return None if data is None else REDACTED


def _get_client(settings: Settings) -> Any:
    global _client
    if _client is None:
        from langfuse import Langfuse

        _client = Langfuse(
            public_key=settings.langfuse_public_key.get_secret_value(),
            secret_key=settings.langfuse_secret_key.get_secret_value(),
            base_url=settings.langfuse_base_url,
            environment=settings.app_env,
            mask=None if settings.langfuse_capture_content else redact_all,
        )
    return _client


def get_callbacks(settings: Settings | None = None) -> list[BaseCallbackHandler]:
    """[Langfuse CallbackHandler] when tracing is enabled, else []. Never raises."""
    settings = settings or get_settings()
    if not tracing_enabled(settings):
        return []
    try:
        from langfuse.langchain import CallbackHandler

        client = _get_client(settings)
        return [CallbackHandler(public_key=settings.langfuse_public_key.get_secret_value())] if client else []
    except Exception as exc:  # noqa: BLE001 - tracing must never break advice
        logger.warning("Langfuse tracing disabled for this run (%s)", type(exc).__name__)
        return []


def trace_config(
    *,
    run_name: str,
    role: str | None = None,
    provider_order: list[str] | None = None,
    extra_tags: list[str] | None = None,
    settings: Settings | None = None,
) -> RunnableConfig:
    """RunnableConfig for one AI run: callbacks + tags (prompt version, role, providers).

    The actual provider that answered is recorded per call in response_metadata
    ("ecohealth_provider") and as a run tag "provider:<name>".
    """
    settings = settings or get_settings()
    tags = [f"prompt:{PROMPT_VERSION}"]
    if role:
        tags.append(f"role:{role}")
    tags += [f"provider_order:{','.join(provider_order or settings.llm_providers)}"]
    tags += extra_tags or []
    return {
        "run_name": run_name,
        "callbacks": get_callbacks(settings),
        "tags": tags,
        "metadata": {"langfuse_tags": tags, "prompt_version": PROMPT_VERSION},
    }


def flush() -> None:
    """Send buffered traces (call on application shutdown)."""
    if _client is not None:
        try:
            _client.flush()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Langfuse flush failed (%s)", type(exc).__name__)
