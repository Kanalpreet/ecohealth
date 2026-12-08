"""Knowledge cards: short, cited summaries in Markdown with YAML front matter.

One file per card in backend/knowledge/cards/<id>.md:

    ---
    id: heat-stroke-emergency          # stable, kebab-case, equal to the file name
    source_id: ndma_heat               # key of app.ai.fallback_config.SOURCES
    title: "Heat stroke is an emergency"
    publisher: "..."
    source_title: "..."
    year: 2019                         # or null when not verified
    url: null                          # set only when url_verified is true
    url_verified: false
    topics: [heat, emergency_signs]
    conditions: [none, elderly]        # "none" = applies to everyone
    audience: general                  # general | travellers | caregivers
    review_status: needs_medical_review
    card_version: 1
    ---
    Body in plain Markdown (paragraphs, "- " lists, optional "## " headings).

validate_cards() runs the checks that need other modules (approved sources, safety
filter); load_cards() only parses and checks each card on its own.
"""

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.ai.knowledge import config as cfg
from app.ai.knowledge.errors import KnowledgeCardError

_FRONT_MATTER = re.compile(r"\A---\s*\n(?P<meta>.*?)\n---\s*\n(?P<body>.*)\Z", re.DOTALL)
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’.\-]*")


def word_count(text: str) -> int:
    return len(_WORD.findall(text))


class KnowledgeCard(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=80)
    source_id: str = Field(pattern=r"^[a-z0-9_]+$")
    title: str = Field(min_length=5, max_length=120)
    publisher: str = Field(min_length=2, max_length=200)
    source_title: str = Field(min_length=2, max_length=300)
    year: int | None = Field(default=None, ge=1990, le=2100)
    url: str | None = Field(default=None, pattern=r"^https://\S+$")
    url_verified: bool
    topics: tuple[cfg.Topic, ...] = Field(min_length=1)
    conditions: tuple[cfg.Condition, ...] = Field(min_length=1)
    audience: cfg.Audience
    review_status: cfg.ReviewStatus
    card_version: int = Field(ge=1)
    body: str = Field(min_length=1)

    @field_validator("topics", "conditions")
    @classmethod
    def no_duplicates(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value):
            raise ValueError("lists a value twice")
        return value

    @model_validator(mode="after")
    def url_matches_verification(self) -> "KnowledgeCard":
        if self.url_verified and self.url is None:
            raise ValueError("url_verified is true but url is null")
        if not self.url_verified and self.url is not None:
            raise ValueError("url must be null until it is verified (url_verified: true)")
        return self

    @property
    def words(self) -> int:
        return word_count(self.body)


def parse_card(text: str, file_name: str = "<card>") -> KnowledgeCard:
    """Parse one card file. Raises KnowledgeCardError naming the file and the problem."""
    match = _FRONT_MATTER.match(text.replace("\r\n", "\n"))
    if not match:
        raise KnowledgeCardError(f"{file_name}: missing YAML front matter between '---' lines")
    try:
        meta = yaml.safe_load(match.group("meta"))
    except yaml.YAMLError as error:
        raise KnowledgeCardError(f"{file_name}: invalid YAML front matter ({error.__class__.__name__})") from None
    if not isinstance(meta, dict):
        raise KnowledgeCardError(f"{file_name}: front matter must be a mapping")
    if "body" in meta:
        raise KnowledgeCardError(f"{file_name}: 'body' is not a front matter field")
    try:
        return KnowledgeCard(**meta, body=match.group("body").strip())
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'card'}: {e['msg']}"
            for e in error.errors(include_input=False, include_url=False)
        )
        raise KnowledgeCardError(f"{file_name}: {problems}") from None


def load_cards(cards_dir: Path) -> list[KnowledgeCard]:
    """All cards in cards_dir (*.md), sorted by id. Ids must be unique and match file names."""
    if not cards_dir.is_dir():
        raise KnowledgeCardError(f"knowledge cards folder not found: {cards_dir.name}")
    cards: list[KnowledgeCard] = []
    seen: set[str] = set()
    for path in sorted(cards_dir.glob("*.md")):
        card = parse_card(path.read_text(encoding="utf-8"), path.name)
        if card.id != path.stem:
            raise KnowledgeCardError(f"{path.name}: id '{card.id}' must equal the file name '{path.stem}'")
        if card.id in seen:
            raise KnowledgeCardError(f"{path.name}: duplicate card id '{card.id}'")
        seen.add(card.id)
        cards.append(card)
    if not cards:
        raise KnowledgeCardError(f"no knowledge cards (*.md) in {cards_dir.name}")
    return sorted(cards, key=lambda c: c.id)


def validate_cards(cards: list[KnowledgeCard]) -> list[str]:
    """Cross-checks for the whole set; returns problems (empty = all good).

    - every card's source_id is an approved source, and its URL matches the source's URL;
    - every approved source has at least one card;
    - word count within CARD_MIN_WORDS..CARD_MAX_WORDS;
    - title and body pass the deterministic safety filter (no doses, medicine names,
      diagnosis or medication changes).
    """
    from app.ai.fallback_config import SOURCES  # local imports: keep card parsing standalone
    from app.ai.safety import check_text

    problems: list[str] = []
    ids = [c.id for c in cards]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        problems.append(f"{dup}: duplicate card id")
    for card in cards:
        source = SOURCES.get(card.source_id)
        if source is None:
            problems.append(f"{card.id}: unknown source_id '{card.source_id}'")
        elif card.url != source.url:
            problems.append(f"{card.id}: url differs from SOURCES['{card.source_id}'].url")
        if not cfg.CARD_MIN_WORDS <= card.words <= cfg.CARD_MAX_WORDS:
            problems.append(f"{card.id}: {card.words} words (allowed {cfg.CARD_MIN_WORDS}-{cfg.CARD_MAX_WORDS})")
        for v in check_text(f"{card.title}.\n{card.body}"):
            problems.append(f"{card.id}: safety rule '{v.rule}' matched '{v.excerpt}'")
    used = {c.source_id for c in cards}
    for source_id in sorted(set(SOURCES) - used):
        problems.append(f"source '{source_id}' has no knowledge card")
    return problems
