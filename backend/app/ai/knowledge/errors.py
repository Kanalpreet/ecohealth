"""Errors of the knowledge base. Messages never contain user queries or personal data."""


class KnowledgeError(RuntimeError):
    """Base class. The advice flow (A3) treats any KnowledgeError as "use template advice"."""


class KnowledgeIndexMissing(KnowledgeError):
    """The vector index has not been built (or was deleted)."""

    def __init__(self) -> None:
        super().__init__(
            "The health knowledge index is missing. Build it with "
            "'backend\\.venv\\Scripts\\python.exe scripts\\build_knowledge_index.py'. "
            "Until then the advice flow uses template advice."
        )


class KnowledgeModelUnavailable(KnowledgeError):
    """The embedding model is not in the cache and could not be downloaded."""


class KnowledgeCardError(KnowledgeError):
    """A knowledge card file is invalid (front matter, duplicate id, ...)."""
