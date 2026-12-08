"""Structured outputs of the A3 agents (validated with ainvoke_structured).

None of them has a level or score field: agents can never produce or change one.
"""

from pydantic import BaseModel, Field


class MemberSituation(BaseModel):
    label: str = Field(max_length=40, description="The label exactly as given, e.g. 'Member 1'.")
    summary: str = Field(min_length=10, max_length=400)


class Situation(BaseModel):
    """Context analyst: a short situation summary per member label."""

    members: list[MemberSituation] = Field(min_length=1, max_length=10)


class KnowledgeQuery(BaseModel):
    label: str = Field(max_length=40, description="The label this query is mainly for.")
    query: str = Field(min_length=3, max_length=200, description="Short English search query, no names or places.")


class KnowledgeQueries(BaseModel):
    """Health knowledge agent: 1-3 queries for the approved knowledge base."""

    queries: list[KnowledgeQuery] = Field(min_length=1, max_length=3)


class SafetyVerdict(BaseModel):
    """Safety reviewer (LLM check, after the deterministic filter passed)."""

    safe: bool
    problems: list[str] = Field(default_factory=list, max_length=5)
