"""Groq fixes: tool_use_failed is retried, bad-request detail is safe, strict JSON schema."""

import asyncio

import pytest

from app.ai.graph.schemas import KnowledgeQueries
from app.ai.llm.errors import bad_request_detail, classify
from app.ai.llm.fake import FakeChatModel, FakeHTTPError, fake_resilient, tool_call
from app.ai.llm.structured import ainvoke_structured, strict_json_schema

pytestmark = pytest.mark.unit


class GroqBadRequest(FakeHTTPError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(400)
        self.body = {"error": {"code": code, "message": message, "failed_generation": "SECRET model output"}}


def test_tool_use_failed_is_retried_on_the_same_provider():
    assert classify(GroqBadRequest("tool_use_failed", "Failed to parse tool call arguments as JSON")) == "tool_use_failed"
    assert classify(GroqBadRequest("invalid_request_error", "bad")) == "bad_request"
    fake = FakeChatModel([GroqBadRequest("tool_use_failed", "x"), tool_call("KnowledgeQueries", {
        "queries": [{"label": "Member 1", "query": "smog asthma"}]})])
    result = asyncio.run(ainvoke_structured(fake_resilient(("groq", fake)), KnowledgeQueries, []))
    assert result.value.queries[0].query == "smog asthma"


def test_bad_request_detail_has_code_and_message_but_never_the_failed_output():
    detail = bad_request_detail(GroqBadRequest("tool_use_failed", "Tool choice is required"))
    assert detail == "code=tool_use_failed message='Tool choice is required'"
    assert "SECRET" not in detail
    assert bad_request_detail(ValueError("no body")) == ""


def test_strict_json_schema_closes_every_object_and_requires_all_fields():
    schema = strict_json_schema(KnowledgeQueries)
    query = schema["$defs"]["KnowledgeQuery"]
    for node in (schema, query):
        assert node["additionalProperties"] is False and set(node["required"]) == set(node["properties"])
    assert "default" not in str(schema)
