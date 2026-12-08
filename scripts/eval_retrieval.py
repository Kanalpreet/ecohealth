"""Evaluate retrieval quality on backend/knowledge/eval/questions.yaml (go A2).

Run from the repository root (build the index first):

    backend\\.venv\\Scripts\\python.exe scripts\\eval_retrieval.py

Prints hit@1, hit@3 and MRR overall and per topic, the average query time, peak memory
and every question whose expected card is not in the top 3. Target: hit@3 >= 0.80.
Fully local: no database, no hosted API, no LLM.
"""

import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.ai.knowledge.errors import KnowledgeError  # noqa: E402
from app.ai.knowledge.evaluation import default_search, evaluate, load_questions  # noqa: E402
from app.ai.knowledge.metrics import peak_rss_mb  # noqa: E402
from app.ai.knowledge.retrieval import get_retriever  # noqa: E402

QUESTIONS = BACKEND_DIR / "knowledge" / "eval" / "questions.yaml"
TARGET_HIT3 = 0.80


def main() -> int:
    questions = load_questions(QUESTIONS)
    start = time.perf_counter()
    try:
        retriever = get_retriever()
        retriever.embedder.embed_query("warm-up")  # exclude model loading from query times
    except KnowledgeError as error:
        print(f"Cannot evaluate: {error}")
        return 1
    load_seconds = time.perf_counter() - start
    report = evaluate(questions, default_search(retriever))

    o = report.overall.as_dict()
    print(f"Retrieval evaluation: {o['n']} questions (min score {retriever.min_score})")
    print(f"  overall  hit@1 {o['hit@1']:.3f}  hit@3 {o['hit@3']:.3f}  MRR {o['mrr']:.3f}")
    for topic, scores in sorted(report.per_topic.items()):
        s = scores.as_dict()
        print(f"  {topic:<16} n={s['n']:<3} hit@1 {s['hit@1']:.3f}  hit@3 {s['hit@3']:.3f}  MRR {s['mrr']:.3f}")
    print(f"  model + index load : {load_seconds:.1f} s")
    print(f"  average query time : {report.avg_query_ms} ms")
    print(f"  peak RAM (process) : {peak_rss_mb()} MB")
    if report.misses:
        print(f"Misses (expected card not in top 3): {len(report.misses)}")
        for m in report.misses:
            print(f"  - {m['id']}: {m['question']!r}\n      expected {m['expected']}, got {m['got']} (rank {m['rank']})")
    ok = o["hit@3"] >= TARGET_HIT3
    print(f"Target hit@3 >= {TARGET_HIT3}: {'MET' if ok else 'NOT MET'}")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
