"""Live LLM smoke tests: one tiny, harmless structured prompt per provider.

Run:  .\\.venv\\Scripts\\python.exe -m pytest -m external -k llm -v
Skipped per provider without its key (Groq, Gemini) or when Ollama is not running.
NO health or personal data is ever sent here. Keys are never printed.
"""

import asyncio

import pytest
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.ai.errors import AIUnavailable
from app.ai.llm import ainvoke_structured, get_chat_model
from app.ai.llm.providers import ollama_reachable
from app.core.config import ConfigurationError, Settings, get_settings
from tests.external.test_live_apis import require_host

pytestmark = pytest.mark.external


class Pong(BaseModel):
    word: str = Field(description="The word pong, lowercase.")
    number: int = Field(description="The number two as a digit.")


MESSAGES = [
    SystemMessage("You are a test endpoint. Answer only with the requested tool call."),
    HumanMessage("Call the Pong tool with word='pong' and number=2."),
]


def settings_for(provider: str) -> Settings:
    get_settings.cache_clear()
    try:
        base = get_settings()
    except ConfigurationError:
        pytest.skip("backend/.env is not configured")
    return base.model_copy(update={"llm_provider_order": provider, "ai_enabled": True, "llm_max_retries": 1})


@pytest.mark.parametrize(
    ("provider", "key_field", "host"),
    [("groq", "groq_api_key", "api.groq.com"), ("gemini", "gemini_api_key", "generativelanguage.googleapis.com"), ("ollama", None, None)],
)
def test_provider_returns_small_structured_object(provider, key_field, host):
    settings = settings_for(provider)
    if key_field and getattr(settings, key_field) is None:
        pytest.skip(f"{key_field.upper()} is not configured")
    if host:
        require_host(host)
    if provider == "ollama" and not ollama_reachable(settings.ollama_base_url):
        pytest.skip("Ollama is not running")
    model = get_chat_model("advisor", settings)
    try:
        result = asyncio.run(ainvoke_structured(model, Pong, MESSAGES))
    except AIUnavailable as exc:
        pytest.fail(f"{provider} failed: {exc.attempts}", pytrace=False)
    assert result.provider == provider
    assert result.value.word.strip().lower() == "pong" and result.value.number == 2
