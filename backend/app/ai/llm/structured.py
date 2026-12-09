"""Structured output: ask for a Pydantic object, validate, retry once, then fall back.

Per provider (in order):
  1. Groq: strict json_schema response format (constrained decoding: always valid JSON;
     forced tool calls on Groq's gpt-oss models often fail with "tool_use_failed");
     other providers: the schema as a forced tool call (Gemini, Ollama, test fakes);
  2. if the answer is missing or fails validation (schema or the caller's extra
     validator, e.g. the safety filter), call ONCE more with the validation errors;
  3. still invalid, or a transport failure after ResilientChatModel's retries ->
     next provider.
After the last provider: AIUnavailable (callers show the template advice).
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Generic, TypeVar

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, ValidationError

from app.ai.errors import AIUnavailable
from app.ai.llm.resilient import ResilientChatModel

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
Validator = Callable[[BaseModel], list[str]]

MAX_PROBLEMS_IN_RETRY = 8
MAX_PROBLEM_LENGTH = 200


@dataclass
class StructuredResult(Generic[T]):
    value: T
    provider: str
    model: str
    attempts: list[str] = field(default_factory=list)  # failures before success, e.g. "groq: invalid_output"


def _validation_problems(error: BaseException | None) -> list[str]:
    """Field paths + messages only (never the model's raw input)."""
    current = error
    while current is not None:
        if isinstance(current, ValidationError):
            return [
                f"{'.'.join(str(p) for p in item['loc']) or 'root'}: {item['msg']}"
                for item in current.errors(include_input=False, include_url=False)
            ]
        current = current.__cause__ or current.__context__
    return [f"output could not be parsed ({type(error).__name__})"] if error is not None else []


def strict_json_schema(schema: type[BaseModel]) -> dict:
    """Pydantic JSON schema in the shape strict mode needs: every object closed
    (additionalProperties false) with all its properties required, no defaults."""
    out = schema.model_json_schema()

    def fix(node: object) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"])
            node.pop("default", None)
            for value in node.values():
                fix(value)
        elif isinstance(node, list):
            for value in node:
                fix(value)

    fix(out)
    return out


def _uses_json_schema(llm: ResilientChatModel) -> bool:
    return bool(llm.providers) and type(llm.providers[0].base).__name__ == "ChatGroq"


class _JsonSchemaRunnable:
    """Groq: ask for strict JSON and parse it into the same {parsed, parsing_error} shape."""

    def __init__(self, llm: ResilientChatModel, schema: type[BaseModel]) -> None:
        response_format = {
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "schema": strict_json_schema(schema), "strict": True},
        }
        self.bound = llm.bind(response_format=response_format)
        self.schema = schema

    async def ainvoke(self, messages: list[BaseMessage], config: RunnableConfig | None = None) -> dict:
        message = await self.bound.ainvoke(messages, config=config)
        content = message.content if isinstance(message, AIMessage) else ""
        try:
            return {"parsed": self.schema.model_validate_json(content if isinstance(content, str) else ""),
                    "parsing_error": None}
        except ValidationError as exc:
            return {"parsed": None, "parsing_error": exc}


def _retry_message(schema: type[BaseModel], problems: list[str]) -> HumanMessage:
    listed = "\n".join(f"- {p[:MAX_PROBLEM_LENGTH]}" for p in problems[:MAX_PROBLEMS_IN_RETRY])
    return HumanMessage(
        content=(
            f"Your previous answer was not valid. Problems:\n{listed}\n"
            f"Answer again with one {schema.__name__} that fixes every problem."
        )
    )


async def ainvoke_structured(
    llm: ResilientChatModel,
    schema: type[T],
    messages: Sequence[BaseMessage],
    *,
    validator: Validator | None = None,
    config: RunnableConfig | None = None,
) -> StructuredResult[T]:
    attempts: list[str] = list(llm.skipped)
    retry_after: float | None = None
    for provider in llm.providers:
        single = llm.only(provider.name)
        runnable = (
            _JsonSchemaRunnable(single, schema) if _uses_json_schema(single)
            else single.with_structured_output(schema, include_raw=True)
        )
        conversation = list(messages)
        for try_number in (1, 2):
            try:
                out = await runnable.ainvoke(conversation, config=config)
            except AIUnavailable as exc:  # transport failure, already retried where sensible
                attempts.extend(exc.attempts)
                retry_after = exc.retry_after if exc.retry_after is not None else retry_after
                break
            parsed, error = out.get("parsed"), out.get("parsing_error")
            if error is not None or parsed is None:
                problems = _validation_problems(error) or ["no structured answer was returned"]
            else:
                problems = validator(parsed) if validator else []
            if not problems:
                return StructuredResult(value=parsed, provider=provider.name, model=provider.model_name, attempts=attempts)
            logger.info("LLM provider %s: invalid structured output (try %d, %d problem(s))", provider.name, try_number, len(problems))
            if try_number == 1:
                conversation = [*messages, _retry_message(schema, problems)]
            else:
                attempts.append(f"{provider.name}: invalid_output")
    raise AIUnavailable("no provider returned valid structured output", attempts, retry_after=retry_after)
