"""Retrieval evaluation: hit@1, hit@3 and MRR over a fixed question set.

Questions live in backend/knowledge/eval/questions.yaml:

    - id: q01
      topic: heat                        # used for the per-topic breakdown
      question: "elderly father with heart disease, 44 C in Delhi, evening walk"
      conditions: [heart_disease, elderly]   # optional: what the agent knows about the member
      expected: [heat-heart-disease, heat-outdoor-activity-timing]   # any of these is a hit

A question is a hit@k when ANY expected card is among the first k results. MRR uses the
rank of the first expected card (0 when none is returned).
"""

import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from app.ai.knowledge import config as cfg
from app.ai.knowledge.retrieval import KnowledgeResult

EVAL_K = 5  # results requested per question


class EvalQuestion(BaseModel):
    id: str
    topic: cfg.Topic
    question: str = Field(min_length=5)
    conditions: list[cfg.Condition] | None = None
    expected: list[str] = Field(min_length=1)


def load_questions(path: Path) -> list[EvalQuestion]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [EvalQuestion(**item) for item in data]


@dataclass
class Scores:
    n: int = 0
    hit1: int = 0
    hit3: int = 0
    rr: float = 0.0

    def add(self, rank: int | None) -> None:
        self.n += 1
        if rank is not None:
            self.hit1 += rank == 1
            self.hit3 += rank <= 3
            self.rr += 1.0 / rank

    def as_dict(self) -> dict[str, float]:
        n = self.n or 1
        return {"n": self.n, "hit@1": round(self.hit1 / n, 3), "hit@3": round(self.hit3 / n, 3), "mrr": round(self.rr / n, 3)}


@dataclass
class EvalReport:
    overall: Scores = field(default_factory=Scores)
    per_topic: dict[str, Scores] = field(default_factory=lambda: defaultdict(Scores))
    misses: list[dict] = field(default_factory=list)  # not in the top 3
    query_ms: list[float] = field(default_factory=list)

    @property
    def avg_query_ms(self) -> float:
        return round(sum(self.query_ms) / len(self.query_ms), 1) if self.query_ms else 0.0


SearchFn = Callable[[EvalQuestion], list[KnowledgeResult]]


def evaluate(questions: list[EvalQuestion], search: SearchFn) -> EvalReport:
    report = EvalReport()
    for q in questions:
        start = time.perf_counter()
        results = search(q)
        report.query_ms.append((time.perf_counter() - start) * 1000)
        returned = [r.card_id for r in results]
        rank = next((i + 1 for i, card_id in enumerate(returned) if card_id in q.expected), None)
        report.overall.add(rank)
        report.per_topic[q.topic].add(rank)
        if rank is None or rank > 3:
            report.misses.append({"id": q.id, "question": q.question, "expected": q.expected, "got": returned[:3], "rank": rank})
    return report


def default_search(retriever) -> SearchFn:
    """How the eval queries the retriever: the question text plus the member's conditions."""
    return lambda q: retriever.search(q.question, conditions=q.conditions, k=EVAL_K)
