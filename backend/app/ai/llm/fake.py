"""FakeChatModel for tests: scripted replies, scripted tool calls and scripted failures.

    fake = FakeChatModel(script=[
        FakeHTTPError(429),                      # raise: rate limited
        TimeoutError(),                          # raise: timeout
        tool_call("get_forecast", {"hours": 6}), # reply with a tool call
        "plain text answer",                     # reply with text
    ])

Each call consumes the next item. Copies made by bind_tools()/model_copy() share the
same script and call log, so a test can inspect everything that was sent.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ConfigDict, Field

from app.ai.llm.resilient import ProviderModel, ResilientChatModel
from app.services.environment.http import RetryPolicy


class FakeHTTPError(Exception):
    """Looks like an SDK HTTP error: has .status_code (429, 500, 401, ...)."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def tool_call(name: str, args: dict[str, Any]) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call_{uuid.uuid4().hex[:8]}"}])


ScriptItem = AIMessage | BaseException | str


@dataclass
class _FakeState:
    script: list[ScriptItem]
    calls: list[list[BaseMessage]] = field(default_factory=list)
    bound_tools: list[Any] = field(default_factory=list)
    tool_choice: str | None = None


class FakeChatModel(BaseChatModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    state: _FakeState = Field(default_factory=lambda: _FakeState(script=[]))

    def __init__(self, script: Sequence[ScriptItem] = (), **kwargs: Any) -> None:
        super().__init__(state=_FakeState(script=list(script)), **kwargs)

    @property
    def _llm_type(self) -> str:
        return "fake-ecohealth"

    @property
    def calls(self) -> list[list[BaseMessage]]:
        return self.state.calls

    @property
    def remaining(self) -> int:
        return len(self.state.script)

    def bind_tools(self, tools: Sequence[Any], *, tool_choice: str | None = None, **kwargs: Any) -> "FakeChatModel":
        self.state.bound_tools = list(tools)
        self.state.tool_choice = tool_choice
        return self

    def _next(self, messages: list[BaseMessage]) -> ChatResult:
        self.state.calls.append(list(messages))
        if not self.state.script:
            raise AssertionError("FakeChatModel script exhausted")
        item = self.state.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        message = AIMessage(content=item) if isinstance(item, str) else item.model_copy()
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _generate(
        self, messages: list[BaseMessage], stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None, **kwargs: Any,
    ) -> ChatResult:
        return self._next(messages)

    async def _agenerate(
        self, messages: list[BaseMessage], stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None, **kwargs: Any,
    ) -> ChatResult:
        return self._next(messages)


async def _no_sleep(_: float) -> None:
    return None


def fake_resilient(*providers: tuple[str, FakeChatModel], max_retries: int = 2) -> ResilientChatModel:
    """A ResilientChatModel over fakes, with no real sleeping between retries."""
    return ResilientChatModel(
        providers=[ProviderModel(name, f"fake-{name}", model, model) for name, model in providers],
        max_retries=max_retries,
        retry_policy=RetryPolicy(attempts=max_retries + 1, base_delay=0.0, max_delay=0.0),
        sync_sleep=lambda _: None,
        async_sleep=_no_sleep,
    )
