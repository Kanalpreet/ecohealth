"""Structured output: ask for a Pydantic object, validate, retry once, then fall back.

Per provider (in order):
  1. call with the schema as a forced tool call (works on Groq, Gemini and Ollama);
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

from langchain_core.messages import BaseMessage, HumanMessage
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


def _retry_message(schema: type[BaseModel], problems: list[str]) -> HumanMessage:
    listed = "\n".join(f"- {p[:MAX_PROBLEM_LENGTH]}" for p in problems[:MAX_PROBLEMS_IN_RETRY])
    return HumanMessage(
        content=(
            f"Your previous answer was not valid. Problems:\n{listed}\n"
            f"Answer again by calling the {schema.__name__} tool once, with arguments that fix every problem."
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
    for provider in llm.providers:
        runnable = llm.only(provider.name).with_structured_output(schema, include_raw=True)
        conversation = list(messages)
        for try_number in (1, 2):
            try:
                out = await runnable.ainvoke(conversation, config=config)
            except AIUnavailable as exc:  # transport failure, already retried where sensible
                attempts.extend(exc.attempts)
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
    raise AIUnavailable("no provider returned valid structured output", attempts)
