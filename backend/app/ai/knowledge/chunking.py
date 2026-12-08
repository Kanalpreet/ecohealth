"""Split cards into chunks for the vector index.

Cards are short (at most 300 words, about 400 tokens), so most cards become ONE chunk.
Longer cards are split at headings and paragraph ends:

- a "## heading" always starts a new chunk;
- paragraphs are added while the chunk stays within CHUNK_MAX_TOKENS, and a chunk is
  closed at a paragraph end once it reaches CHUNK_TARGET_TOKENS;
- a paragraph longer than CHUNK_MAX_TOKENS is split between sentences;
- each chunk after the first starts with the last ~CHUNK_OVERLAP_TOKENS of the previous
  one, so a fact cut at a boundary is still found.

Token counts are estimated from words (no tokenizer needed, fully deterministic).
"""

import math
import re
from dataclasses import dataclass

from app.ai.knowledge import config as cfg
from app.ai.knowledge.cards import KnowledgeCard, word_count

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def estimate_tokens(text: str) -> int:
    return math.ceil(word_count(text) * cfg.TOKENS_PER_WORD)


@dataclass(frozen=True)
class Chunk:
    card_id: str
    index: int  # 0-based position within the card
    text: str  # the card text of this chunk (shown to the agent)
    embed_text: str  # title + text + topic/condition words (what is embedded)

    @property
    def chunk_id(self) -> str:
        return f"{self.card_id}#{self.index}"


def _blocks(body: str) -> list[tuple[bool, str]]:
    """(is_heading, text) blocks: headings, and paragraphs separated by blank lines."""
    out: list[tuple[bool, str]] = []
    for para in re.split(r"\n\s*\n", body.strip()):
        lines = para.strip().splitlines()
        while lines and lines[0].lstrip().startswith("#"):
            out.append((True, lines.pop(0).strip()))
        if lines:
            out.append((False, "\n".join(line.rstrip() for line in lines)))
    return out


def _split_long(text: str, max_tokens: int) -> list[str]:
    """Split one long paragraph between sentences (or words, as a last resort)."""
    parts: list[str] = []
    current = ""
    for sentence in _SENTENCE.split(text):
        candidate = f"{current} {sentence}".strip()
        if current and estimate_tokens(candidate) > max_tokens:
            parts.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        parts.append(current)
    out: list[str] = []
    max_words = max(1, int(max_tokens / cfg.TOKENS_PER_WORD))
    for part in parts:  # a single very long sentence
        words = part.split()
        out.extend(" ".join(words[i:i + max_words]) for i in range(0, len(words), max_words))
    return out


def _overlap_tail(text: str, overlap_tokens: int) -> str:
    words = text.split()
    n = int(overlap_tokens / cfg.TOKENS_PER_WORD)
    return " ".join(words[-n:]) if n > 0 and len(words) > n else ""


def _embed_text(card: KnowledgeCard, text: str) -> str:
    topics = "; ".join(cfg.TOPIC_LABELS[t] for t in card.topics)
    conditions = "; ".join(cfg.CONDITION_LABELS[c] for c in card.conditions)
    return f"{card.title}\n{text}\nTopics: {topics}. Relevant for: {conditions}."


def chunk_card(
    card: KnowledgeCard,
    max_tokens: int = cfg.CHUNK_MAX_TOKENS,
    target_tokens: int = cfg.CHUNK_TARGET_TOKENS,
    overlap_tokens: int = cfg.CHUNK_OVERLAP_TOKENS,
) -> list[Chunk]:
    if not 0 <= overlap_tokens < target_tokens <= max_tokens:
        raise ValueError("need 0 <= overlap_tokens < target_tokens <= max_tokens")
    texts: list[str] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            texts.append("\n\n".join(current))
            current.clear()

    def start_after(previous: str) -> None:
        tail = _overlap_tail(previous, overlap_tokens)
        if tail:
            current.append(f"... {tail}")

    for is_heading, block in _blocks(card.body):
        if is_heading:
            if any(not c.startswith("... ") for c in current):
                flush()
            current.clear()  # no overlap across a heading: a new section starts
            current.append(block)
            continue
        pieces = [block] if estimate_tokens(block) <= max_tokens else _split_long(block, max_tokens - overlap_tokens)
        for piece in pieces:
            joined = "\n\n".join([*current, piece])
            if current and estimate_tokens(joined) > max_tokens:
                if all(c.startswith("... ") for c in current):
                    current.clear()  # overlap does not fit: start without it
                else:
                    flush()
                    start_after(texts[-1])
                    if estimate_tokens("\n\n".join([*current, piece])) > max_tokens:
                        current.clear()
            current.append(piece)
            if estimate_tokens("\n\n".join(current)) >= target_tokens:
                flush()
                start_after(texts[-1])
    # drop a trailing chunk that only holds overlap
    if current and not all(c.startswith("... ") for c in current):
        flush()
    return [Chunk(card.id, i, text, _embed_text(card, text)) for i, text in enumerate(texts)]


def chunk_cards(cards: list[KnowledgeCard], **settings: int) -> list[Chunk]:
    return [chunk for card in cards for chunk in chunk_card(card, **settings)]
