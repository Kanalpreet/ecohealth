"""Classify provider exceptions without depending on each SDK's class hierarchy.

Only the error KIND is ever logged (with the provider name): never the message text,
which can echo prompts, and never request headers, which hold API keys.
"""

import asyncio
from typing import Literal

import httpx

ErrorKind = Literal["timeout", "rate_limit", "server", "auth", "bad_request", "connection", "other"]

# Worth retrying on the SAME provider (transient). Everything else moves on at once.
RETRYABLE: frozenset[str] = frozenset({"timeout", "rate_limit", "server"})


def _status(exc: BaseException) -> int | None:
    for attr in ("status_code", "code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int) and not isinstance(value, bool) and 100 <= value < 600:
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) and 100 <= value < 600 else None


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
