"""Build (or rebuild) the local health knowledge index (go A2, docs/ai.md section 11).

Run from the repository root:

    backend\\.venv\\Scripts\\python.exe scripts\\build_knowledge_index.py           # build if out of date
    backend\\.venv\\Scripts\\python.exe scripts\\build_knowledge_index.py --force   # always rebuild

Validates every card first (front matter, sources, word limit, safety filter) and refuses
to build when a card is invalid. The embedding model is downloaded once into
KNOWLEDGE_MODEL_CACHE_DIR. Prints card/chunk counts, the knowledge version, model and
index sizes, build time and peak memory. No database, no hosted API, no LLM.
"""

import argparse
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.ai.knowledge.cards import load_cards, validate_cards  # noqa: E402
from app.ai.knowledge.embeddings import FastEmbedEmbedder  # noqa: E402
from app.ai.knowledge.errors import KnowledgeError  # noqa: E402
from app.ai.knowledge.index import KnowledgeIndex, index_exists, knowledge_version  # noqa: E402
from app.ai.knowledge.metrics import dir_size_mb, peak_rss_mb  # noqa: E402
from app.core.config import get_settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="rebuild even if the version is unchanged")
    args = parser.parse_args()

    settings = get_settings()
    try:
        cards = load_cards(settings.knowledge_cards_dir)
    except KnowledgeError as error:
        print(f"Invalid cards: {error}")
        return 1
    problems = validate_cards(cards)
    if problems:
        print(f"{len(problems)} card problem(s); index NOT built:")
        for p in problems:
            print(f"  - {p}")
        return 1

    embedder = FastEmbedEmbedder(settings.knowledge_embedding_model, settings.knowledge_model_cache_dir)
    index = KnowledgeIndex(settings.knowledge_index_dir)
    version = knowledge_version(cards, embedder.name)
    if not args.force and index_exists(settings.knowledge_index_dir):
        try:
            if index.stored_version == version:
                print(f"Index is up to date (version {version}, {index.count()} chunks). Use --force to rebuild.")
                return 0
        except KnowledgeError:
            pass

    start = time.perf_counter()
    try:
        embedder.embed_query("warm-up")  # loads (or downloads once) the model
    except KnowledgeError as error:
        print(f"Embedding model unavailable: {error}")
        return 1
    model_seconds = time.perf_counter() - start
    report = index.build(cards, embedder)

    print("Health knowledge index built")
    print(f"  cards / chunks     : {report.cards} / {report.chunks}")
    print(f"  knowledge version  : {report.version}")
    print(f"  embedding model    : {embedder.name} (local ONNX via fastembed)")
    print(f"  model load         : {model_seconds:.1f} s (includes a first-time download)")
    print(f"  build (embed+store): {report.seconds:.1f} s")
    print(f"  model cache size   : {dir_size_mb(settings.knowledge_model_cache_dir)} MB")
    print(f"  index size         : {dir_size_mb(settings.knowledge_index_dir)} MB")
    print(f"  peak RAM (process) : {peak_rss_mb()} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
