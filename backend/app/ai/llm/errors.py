"""Classify provider exceptions without depending on each SDK's class hierarchy.

Only the error KIND is ever logged (with the provider name): never the message text,
which can echo prompts, and never request headers, which hold API keys.
"""

import asyncio
from typing import Literal

import httpx

ErrorKind = Literal["timeout", "rate_limit", "server", "auth", "tool_use_failed", "json_validate_failed",
                   "bad_request", "connection", "other"]

# Worth retrying on the SAME provider (transient). Everything else moves on at once.
# tool_use_failed: Groq rejected the model's own tool call (none made, or invalid JSON). The
# output is sampled, so a new attempt usually succeeds.
RETRYABLE: frozenset[str] = frozenset({"timeout", "rate_limit", "server", "tool_use_failed"})


def _status(exc: BaseException) -> int | None:
    for attr in ("status_code", "code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int) and not isinstance(value, bool) and 100 <= value < 600:
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) and 100 <= value < 600 else None


def error_code(exc: BaseException) -> str | None:
    """The provider's error code from an SDK error body, e.g. Groq's "tool_use_failed"."""
    body = getattr(exc, "body", None)
    error = body.get("error", body) if isinstance(body, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) else None


def _classify_one(exc: BaseException) -> ErrorKind:
    name = type(exc).__name__.lower()
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException)) or "timeout" in name:
        return "timeout"
    status = _status(exc)
    if status is not None:
        if status == 429:
            return "rate_limit"
        if status == 408:
            return "timeout"
        if status >= 500:
            return "server"
        if status in (401, 403):
            return "auth"
        if status == 400 and error_code(exc) == "tool_use_failed":
            return "tool_use_failed"
        if status == 400 and error_code(exc) == "json_validate_failed":  # Groq: output broke the JSON schema
            return "json_validate_failed"
        if status >= 400:
            return "bad_request"
    if "ratelimit" in name or "resourceexhausted" in name:
        return "rate_limit"
    if "authentication" in name or "permissiondenied" in name:
        return "auth"
    if isinstance(exc, (ConnectionError, httpx.TransportError)) or "connect" in name:
        return "connection"
    return "other"


def classify(exc: BaseException) -> ErrorKind:
    """The kind of a provider error; follows __cause__/__context__ when wrappers hide it."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        kind = _classify_one(current)
        if kind != "other":
            return kind
        current = current.__cause__ or current.__context__
    return "other"


MAX_ERROR_DETAIL_LENGTH = 200


def bad_request_detail(exc: BaseException) -> str:
    """Provider error code + message of an HTTP 400, for the log.

    Only the error body's `code`/`type` and `message` are used (truncated). Never the
    prompt, the model's failed output (`failed_generation`) or request headers (API keys).
    """
    body = getattr(exc, "body", None)
    error = body.get("error", body) if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return ""
    code = error.get("code") or error.get("type") or "unknown"
    message = " ".join(str(error.get("message") or "").split())[:MAX_ERROR_DETAIL_LENGTH]
    return f"code={code} message={message!r}"
