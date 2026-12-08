"""Health knowledge base and local retrieval (go A2). See docs/ai.md section 11.

Cards: backend/knowledge/cards/*.md (own-words summaries with citations).
Index: ChromaDB on local disk (KNOWLEDGE_INDEX_DIR), embeddings from a local ONNX model.
"""

from app.ai.knowledge.errors import KnowledgeError, KnowledgeIndexMissing, KnowledgeModelUnavailable
from app.ai.knowledge.retrieval import KnowledgeResult, get_retriever, search_health_knowledge
from app.ai.knowledge.tool import build_search_tool

__all__ = [
    "KnowledgeError",
    "KnowledgeIndexMissing",
    "KnowledgeModelUnavailable",
    "KnowledgeResult",
    "build_search_tool",
    "get_retriever",
    "search_health_knowledge",
]
