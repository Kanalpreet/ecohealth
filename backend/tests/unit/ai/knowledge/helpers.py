"""Tiny synthetic knowledge corpus and a fake embedder for unit tests (no model download)."""

from pathlib import Path

from app.ai.knowledge.cards import KnowledgeCard, parse_card
from app.ai.knowledge.embeddings import HashingEmbedder
from app.ai.knowledge.index import KnowledgeIndex
from app.ai.knowledge.retrieval import KnowledgeRetriever


def card_text(
    card_id: str,
    body: str,
    *,
    title: str = "Test card title",
    topics: str = "heat",
    conditions: str = "none",
    source_id: str = "who_heat",
    url: str | None = None,
    url_verified: bool = False,
    extra: str = "",
) -> str:
    url_line = f'"{url}"' if url else "null"
    return (
        "---\n"
        f"id: {card_id}\n"
        f"source_id: {source_id}\n"
        f'title: "{title}"\n'
        'publisher: "Test Publisher"\n'
        'source_title: "Test Source"\n'
        "year: 2021\n"
        f"url: {url_line}\n"
        f"url_verified: {'true' if url_verified else 'false'}\n"
        f"topics: [{topics}]\n"
        f"conditions: [{conditions}]\n"
        "audience: general\n"
        "review_status: needs_medical_review\n"
        "card_version: 1\n"
        f"{extra}"
        "---\n"
        f"{body}\n"
    )


def make_card(card_id: str, body: str, **kwargs) -> KnowledgeCard:
    return parse_card(card_text(card_id, body, **kwargs), f"{card_id}.md")


# Distinct vocabularies so the hashing embedder separates them clearly.
CORPUS = [
    make_card("heat-tips", "Drink water often in a heat wave and stay out of the midday sun. Heat wave water shade.",
              title="Heat wave water and shade", topics="heat, hydration"),
    make_card("heat-heart", "Heart disease and heat wave: avoid exertion in the hottest hours. Heat heart exertion.",
              title="Heart disease in a heat wave", topics="heat", conditions="heart_disease, elderly"),
    make_card("smog-asthma", "Asthma and smog: keep the inhaler close on smog days with poor AQI. Smog asthma inhaler AQI.",
              title="Asthma on smog days", topics="air_quality", conditions="asthma"),
    make_card("smog-general", "Smog days with poor AQI: move exercise indoors and keep windows closed. Smog AQI indoors.",
              title="Smog days for everyone", topics="air_quality"),
    make_card("mosquito-bites", "Mosquito bites spread dengue: remove standing water and use bed nets. Mosquito dengue nets.",
              title="Mosquito bite prevention", topics="vector_borne, travel_general"),
]

LONG_BODY = "\n\n".join(
    f"Paragraph {i} " + " ".join(f"word{i}x{j}" for j in range(70)) + "." for i in range(8)
)  # about 570 words, several chunks


def write_cards(folder: Path, cards_text: dict[str, str]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in cards_text.items():
        (folder / f"{name}.md").write_text(text, encoding="utf-8")
    return folder


def build_test_index(index_dir: Path, cards=CORPUS) -> KnowledgeIndex:
    index = KnowledgeIndex(index_dir)
    index.build(list(cards), HashingEmbedder())
    return index


def test_retriever(index_dir: Path, min_score: float = 0.15, cards=CORPUS) -> KnowledgeRetriever:
    return KnowledgeRetriever(build_test_index(index_dir, cards), HashingEmbedder(), min_score)


test_retriever.__test__ = False  # a helper, not a pytest test
