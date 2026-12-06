"""Provider layer: order, skipping, retries, fallback, AIUnavailable (fakes only, no network)."""

import asyncio
import logging

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import ValidationError

from app.ai.errors import AIUnavailable
from app.ai.llm import get_chat_model, provider_of
from app.ai.llm.errors import classify
from app.ai.llm.fake import FakeChatModel, FakeHTTPError, fake_resilient, tool_call
from tests.unit.ai.helpers import FAKE_GEMINI_KEY, FAKE_GROQ_KEY, make_settings

pytestmark = pytest.mark.unit

PROMPT = "PRIVATE-PROMPT-TEXT about Member 1"


def run(coro):
    return asyncio.run(coro)


def no_ollama(_url: str) -> bool:
    return False


def yes_ollama(_url: str) -> bool:
    return True


# ---------------------------------------------------------------------------
# Factory: order and skipping
# ---------------------------------------------------------------------------


def test_default_order_is_groq_gemini_ollama():
    assert make_settings().llm_providers == ["groq", "gemini", "ollama"]


def test_providers_follow_configured_order_and_skip_missing_keys():
    settings = make_settings(groq_api_key=FAKE_GROQ_KEY, gemini_api_key=FAKE_GEMINI_KEY)
    model = get_chat_model("advisor", settings, ollama_probe=no_ollama)
    assert model.provider_names == ["groq", "gemini"]
    assert model.skipped == ["ollama: skipped (Ollama not reachable)"]

    model = get_chat_model("advisor", make_settings(gemini_api_key=FAKE_GEMINI_KEY), ollama_probe=yes_ollama)
    assert model.provider_names == ["gemini", "ollama"]
    assert "groq: skipped (no GROQ_API_KEY)" in model.skipped


def test_custom_order_is_respected():
    settings = make_settings(llm_provider_order="ollama, groq", groq_api_key=FAKE_GROQ_KEY)
    model = get_chat_model("context_analyst", settings, ollama_probe=yes_ollama)
    assert model.provider_names == ["ollama", "groq"]


def test_configured_models_and_limits_are_used_and_sdk_retries_are_off():
    settings = make_settings(
        groq_api_key=FAKE_GROQ_KEY, gemini_api_key=FAKE_GEMINI_KEY, groq_model="my-groq-model",
        llm_max_output_tokens=300, llm_temperature=0.3,
    )
    model = get_chat_model("advisor", settings, ollama_probe=yes_ollama)
    groq, gemini, ollama = (p.base for p in model.providers)
    assert groq.model_name == "my-groq-model" and groq.max_tokens == 300 and groq.max_retries == 0
    assert groq.temperature == 0.3
    assert gemini.max_retries == 0 and gemini.max_output_tokens == 300
    assert ollama.num_predict == 300
    assert model.timeout_seconds == settings.llm_timeout_seconds


def test_safety_reviewer_runs_at_temperature_zero():
    model = get_chat_model("safety_reviewer", make_settings(groq_api_key=FAKE_GROQ_KEY), ollama_probe=no_ollama)
    assert model.providers[0].base.temperature == pytest.approx(0.0, abs=1e-6)  # Groq sends 0 as 1e-8


def test_ai_disabled_raises_ai_unavailable():
    with pytest.raises(AIUnavailable, match="disabled"):
        get_chat_model("advisor", make_settings(ai_enabled=False, groq_api_key=FAKE_GROQ_KEY))


def test_no_usable_provider_raises_ai_unavailable_with_reasons():
    with pytest.raises(AIUnavailable) as info:
        get_chat_model("advisor", make_settings(), ollama_probe=no_ollama)
    assert info.value.attempts == [
        "groq: skipped (no GROQ_API_KEY)", "gemini: skipped (no GEMINI_API_KEY)", "ollama: skipped (Ollama not reachable)",
    ]


def test_unknown_role_and_unknown_provider_are_rejected():
    with pytest.raises(ValueError):
        get_chat_model("doctor", make_settings(groq_api_key=FAKE_GROQ_KEY))  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        make_settings(llm_provider_order="groq,openai")
    with pytest.raises(ValidationError):
        make_settings(llm_provider_order="groq,groq")


def test_api_keys_never_appear_in_reprs():
    settings = make_settings(groq_api_key=FAKE_GROQ_KEY, gemini_api_key=FAKE_GEMINI_KEY)
    model = get_chat_model("advisor", settings, ollama_probe=no_ollama)
    for text in (repr(settings), str(settings), repr(model), str(model.providers)):
        assert FAKE_GROQ_KEY not in text and FAKE_GEMINI_KEY not in text


def test_blank_keys_mean_unset():
    settings = make_settings(groq_api_key="  ", gemini_api_key="")
    assert settings.groq_api_key is None and settings.gemini_api_key is None


# ---------------------------------------------------------------------------
# Retries and fallback
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("error", [TimeoutError(), FakeHTTPError(429), FakeHTTPError(500), FakeHTTPError(503)])
def test_transient_errors_are_retried_on_the_same_provider(error):
    first = FakeChatModel([error, "ok from groq"])
    second = FakeChatModel(["should not be called"])
    model = fake_resilient(("groq", first), ("gemini", second))
    reply = run(model.ainvoke([HumanMessage(PROMPT)]))
    assert reply.content == "ok from groq" and provider_of(reply) == "groq"
    assert len(first.calls) == 2 and second.calls == []


def test_persistent_rate_limit_falls_back_after_max_retries():
    first = FakeChatModel([FakeHTTPError(429)] * 3)
    second = FakeChatModel(["ok from gemini"])
    reply = run(fake_resilient(("groq", first), ("gemini", second), max_retries=2).ainvoke(PROMPT))
    assert provider_of(reply) == "gemini"
    assert len(first.calls) == 3  # 1 try + 2 retries


@pytest.mark.parametrize("status", [401, 403, 400, 404, 422])
def test_auth_and_other_4xx_errors_are_never_retried(status):
    first = FakeChatModel([FakeHTTPError(status), "never reached"])
    second = FakeChatModel(["ok from ollama"])
    reply = run(fake_resilient(("groq", first), ("ollama", second)).ainvoke(PROMPT))
    assert provider_of(reply) == "ollama"
    assert len(first.calls) == 1


def test_connection_refused_moves_on_without_retry():
    first = FakeChatModel([httpx.ConnectError("refused"), "never reached"])
    second = FakeChatModel(["ok"])
    run(fake_resilient(("ollama", first), ("groq", second)).ainvoke(PROMPT))
    assert len(first.calls) == 1


def test_all_providers_failing_raises_ai_unavailable_with_kinds():
    model = fake_resilient(
        ("groq", FakeChatModel([FakeHTTPError(401)])),
        ("gemini", FakeChatModel([FakeHTTPError(429)] * 3)),
    )
    model = model.model_copy(update={"skipped": ["ollama: skipped (Ollama not reachable)"]})
    with pytest.raises(AIUnavailable) as info:
        run(model.ainvoke(PROMPT))
    assert info.value.attempts == ["ollama: skipped (Ollama not reachable)", "groq: auth", "gemini: rate_limit"]


def test_sync_invoke_uses_the_same_fallback_rules():
    first = FakeChatModel([FakeHTTPError(401)])
    second = FakeChatModel([FakeHTTPError(500), "sync ok"])
    reply = fake_resilient(("groq", first), ("gemini", second)).invoke(PROMPT)
    assert reply.content == "sync ok" and len(first.calls) == 1 and len(second.calls) == 2


class SlowFake(FakeChatModel):
    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        self.state.calls.append(list(messages))  # record the attempt before hanging
        await asyncio.sleep(3)
        raise AssertionError("should have been cancelled by the timeout")


def test_hard_timeout_per_attempt_counts_as_timeout_and_falls_back():
    slow = SlowFake(["late"] * 3)
    fast = FakeChatModel(["on time"])
    model = fake_resilient(("groq", slow), ("gemini", fast), max_retries=1).model_copy(update={"timeout_seconds": 0.5})
    reply = run(model.ainvoke(PROMPT))
    assert reply.content == "on time" and len(slow.calls) == 2


def test_logs_name_provider_and_error_kind_but_never_prompt_or_key(caplog):
    leaky = FakeHTTPError(401)
    leaky.args = (f"Invalid API key {FAKE_GROQ_KEY} for prompt {PROMPT}",)
    model = fake_resilient(("groq", FakeChatModel([leaky])), ("gemini", FakeChatModel(["ok"])))
    with caplog.at_level(logging.DEBUG):
        run(model.ainvoke(PROMPT))
    assert "groq" in caplog.text and "auth" in caplog.text
    assert FAKE_GROQ_KEY not in caplog.text and "PRIVATE-PROMPT-TEXT" not in caplog.text


# ---------------------------------------------------------------------------
# Tool calling (for the ReAct Context analyst in A3)
# ---------------------------------------------------------------------------


def test_bind_tools_binds_on_every_provider_and_returns_scripted_tool_calls():
    def get_forecast(hours: int) -> str:
        """Hourly forecast for the next N hours."""
        return "..."

    first = FakeChatModel([FakeHTTPError(503)] * 3)
    second = FakeChatModel([tool_call("get_forecast", {"hours": 6})])
    model = fake_resilient(("groq", first), ("gemini", second)).bind_tools([get_forecast])
    reply = run(model.ainvoke(PROMPT))
    assert isinstance(reply, AIMessage)
    assert reply.tool_calls[0]["name"] == "get_forecast" and reply.tool_calls[0]["args"] == {"hours": 6}
    assert first.state.bound_tools == [get_forecast] and second.state.bound_tools == [get_forecast]


# ---------------------------------------------------------------------------
# Error classification of the real SDK exception types
# ---------------------------------------------------------------------------


def _response(status: int) -> httpx.Response:
    return httpx.Response(status, request=httpx.Request("POST", "https://api.example.test/v1/chat"))


def test_classify_real_groq_errors():
    import groq

    assert classify(groq.RateLimitError("limited", response=_response(429), body=None)) == "rate_limit"
    assert classify(groq.AuthenticationError("bad key", response=_response(401), body=None)) == "auth"
    assert classify(groq.InternalServerError("oops", response=_response(502), body=None)) == "server"
    assert classify(groq.APITimeoutError(request=httpx.Request("POST", "https://x.test"))) == "timeout"
    assert classify(groq.APIConnectionError(request=httpx.Request("POST", "https://x.test"))) == "connection"


def test_classify_real_gemini_and_ollama_errors():
    from google.genai import errors as genai_errors
    import ollama

    assert classify(genai_errors.ClientError(429, {"error": {"message": "quota"}})) == "rate_limit"
    assert classify(genai_errors.ClientError(403, {"error": {"message": "denied"}})) == "auth"
    assert classify(genai_errors.ServerError(503, {"error": {"message": "busy"}})) == "server"
    assert classify(ollama.ResponseError("model not found", 404)) == "bad_request"
    assert classify(ollama.ResponseError("overloaded", 503)) == "server"


def test_classify_follows_wrapped_causes():
    try:
        try:
            raise FakeHTTPError(429)
        except FakeHTTPError as inner:
            raise RuntimeError("wrapper") from inner
    except RuntimeError as outer:
        assert classify(outer) == "rate_limit"
    assert classify(ValueError("unexpected")) == "other"
