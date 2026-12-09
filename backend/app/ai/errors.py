"""Errors of the AI layer. Messages never contain prompts, keys or personal data."""


class AIUnavailable(RuntimeError):
    """No LLM could produce a valid answer. Callers show the template advice instead."""

    def __init__(self, reason: str, attempts: list[str] | None = None, retry_after: float | None = None) -> None:
        self.reason = reason
        self.attempts = attempts or []  # e.g. ["groq: rate_limit", "gemini: skipped (no key)"]
        self.retry_after = retry_after  # seconds the provider asked to wait (HTTP 429), if any
        detail = f" ({'; '.join(self.attempts)})" if self.attempts else ""
        super().__init__(f"AI unavailable: {reason}{detail}")


class PrivacyViolation(RuntimeError):
    """Personal data was found in content about to be sent to an LLM or tracer.

    The message names only the KIND of data (e.g. "member name"), never the value.
    """
