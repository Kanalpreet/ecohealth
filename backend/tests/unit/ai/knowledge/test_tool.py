"""The LangChain tool the A3 Health knowledge agent will call."""

import json

import pytest
from pydantic import ValidationError

from app.ai.knowledge.errors import KnowledgeIndexMissing
from app.ai.knowledge.retrieval import KnowledgeResult
from app.ai.knowledge.tool import EMPTY_NOTE, TOOL_NAME, SearchHealthKnowledgeArgs, build_search_tool
from tests.unit.ai.knowledge.helpers import test_retriever

pytestmark = pytest.mark.unit


@pytest.fixture
def tool(tmp_path):
    r = test_retriever(tmp_path / "index")
    return build_search_tool(lambda: r)


def test_tool_name_description_and_schema(tool):
    assert tool.name == TOOL_NAME == "search_health_knowledge"
    assert "approved" in tool.description and "source ids" in tool.description
    props = tool.args_schema.model_json_schema()["properties"]
    assert set(props) == {"query", "topics", "conditions", "k"}
    assert "heat" in json.dumps(props["topics"]) and "asthma" in json.dumps(props["conditions"])


@pytest.mark.parametrize(
    "args",
    [{"query": "x"}, {"query": "heat", "topics": ["weather"]}, {"query": "heat", "conditions": ["flu"]},
     {"query": "heat", "k": 0}, {"query": "heat", "k": 99}],
)
def test_invalid_arguments_are_rejected(args):
    with pytest.raises(ValidationError):
        SearchHealthKnowledgeArgs(**args)


def test_tool_call_returns_passages_with_source_ids(tool):
    message = tool.invoke({
        "type": "tool_call", "id": "call-1", "name": TOOL_NAME,
        "args": {"query": "smog asthma inhaler AQI", "conditions": ["asthma"], "k": 2},
    })
    content = json.loads(message.content)
    assert content["source_ids"] == ["who_heat"]
    assert content["results"][0]["card_id"] == "smog-asthma"
    assert {"card_id", "source_id", "title", "publisher", "year", "text", "score"} <= set(content["results"][0])
    assert all(isinstance(r, KnowledgeResult) for r in message.artifact)
    assert [r.card_id for r in message.artifact] == [r["card_id"] for r in content["results"]]


def test_empty_result_says_so(tool):
    message = tool.invoke({
        "type": "tool_call", "id": "call-2", "name": TOOL_NAME,
        "args": {"query": "quantum chromodynamics lattice gauge"},
    })
    assert json.loads(message.content) == {"results": [], "source_ids": [], "note": EMPTY_NOTE}
    assert message.artifact == []


def test_missing_index_error_reaches_the_caller():
    def missing():
        raise KnowledgeIndexMissing()

    tool = build_search_tool(missing)
    with pytest.raises(KnowledgeIndexMissing):
        tool.invoke({"type": "tool_call", "id": "call-3", "name": TOOL_NAME, "args": {"query": "heat wave"}})
