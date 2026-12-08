"""Structured output: validate, retry once with the errors, then fall back, then AIUnavailable."""

import asyncio

import pytest
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from app.ai.errors import AIUnavailable
from app.ai.llm import ainvoke_structured
from app.ai.llm.fake import FakeChatModel, FakeHTTPError, fake_resilient, tool_call
from app.ai.safety import check_text

pytestmark = pytest.mark.unit

MESSAGES = [HumanMessage("Return a word and a number.")]


class Pong(BaseModel):
    word: str = Field(max_length=10)
    n: int


def run(coro):
    return asyncio.run(coro)


def test_valid_answer_on_first_try():
    fake = FakeChatModel([tool_call("Pong", {"word": "pong", "n": 2})])
    result = run(ainvoke_structured(fake_resilient(("groq", fake)), Pong, MESSAGES))
    assert result.value == Pong(word="pong", n=2)
    assert (result.provider, result.model, result.attempts) == ("groq", "fake-groq", [])
    assert fake.state.tool_choice == "any"  # the schema is a forced tool call


def test_invalid_answer_is_retried_once_with_the_validation_error():
    fake = FakeChatModel([tool_call("Pong", {"word": "pong", "n": "SECRET-not-a-number"}), tool_call("Pong", {"word": "pong", "n": 3})])
    result = run(ainvoke_structured(fake_resilient(("groq", fake)), Pong, MESSAGES))
    assert result.value.n == 3 and result.provider == "groq"
    retry_prompt = fake.calls[1][-1].content
    assert "n:" in retry_prompt and "Pong" in retry_prompt
    assert "SECRET-not-a-number" not in retry_prompt  # field + message only, never the raw value
    assert fake.calls[1][0] == MESSAGES[0]  # the original conversation is kept


def test_missing_tool_call_counts_as_invalid():
    fake = FakeChatModel(["I refuse to use the tool", tool_call("Pong", {"word": "ok", "n": 1})])
    assert run(ainvoke_structured(fake_resilient(("groq", fake)), Pong, MESSAGES)).value.word == "ok"


def test_two_invalid_answers_fall_back_to_the_next_provider():
    first = FakeChatModel([tool_call("Pong", {"word": "x"}), tool_call("Pong", {"n": 1})])
    second = FakeChatModel([tool_call("Pong", {"word": "fine", "n": 7})])
    result = run(ainvoke_structured(fake_resilient(("groq", first), ("gemini", second)), Pong, MESSAGES))
    assert result.provider == "gemini" and result.attempts == ["groq: invalid_output"]
    assert len(first.calls) == 2


def test_transport_failure_falls_back_after_retries():
    first = FakeChatModel([FakeHTTPError(500)] * 3)
    second = FakeChatModel([tool_call("Pong", {"word": "ok", "n": 1})])
    result = run(ainvoke_structured(fake_resilient(("groq", first), ("ollama", second)), Pong, MESSAGES))
    assert result.provider == "ollama" and result.attempts == ["groq: server"]


def test_caller_validator_failures_are_retried_like_schema_errors():
    """A3 passes the safety filter as validator: unsafe text gets one revision."""

    class Advice(BaseModel):
        text: str

    def safety(value: Advice) -> list[str]:
        return [v.message for v in check_text(value.text)]

    fake = FakeChatModel([
        tool_call("Advice", {"text": "Take 2 puffs now."}),
        tool_call("Advice", {"text": "Keep your inhaler with you and use it as prescribed."}),
    ])
    result = run(ainvoke_structured(fake_resilient(("groq", fake)), Advice, MESSAGES, validator=safety))
    assert result.value.text.startswith("Keep your inhaler")
    assert "doses" in fake.calls[1][-1].content


def test_everything_failing_raises_ai_unavailable():
    model = fake_resilient(
        ("groq", FakeChatModel([FakeHTTPError(401)])),
        ("gemini", FakeChatModel([tool_call("Pong", {}), tool_call("Pong", {})])),
    )
    with pytest.raises(AIUnavailable) as info:
        run(ainvoke_structured(model, Pong, MESSAGES))
    assert info.value.attempts == ["groq: auth", "gemini: invalid_output"]
