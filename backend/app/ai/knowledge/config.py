"""Fixed settings of the health knowledge base (go A2). Deployment settings (folders, model,
score threshold) live in app.core.config.Settings (KNOWLEDGE_*).

Any change here that affects the index (chunk sizes, embedding text, query instruction)
changes the knowledge version (index.knowledge_version), so the index is rebuilt.
"""

from typing import Final, Literal, get_args

# Bump when the index layout or the way chunks/embedding texts are built changes.
INDEX_SCHEMA_VERSION: Final = "1"
COLLECTION_NAME: Final = "health_knowledge"

Topic = Literal[
    "heat", "cold", "air_quality", "uv", "altitude", "vector_borne", "travel_general", "hydration", "emergency_signs",
]
Condition = Literal["asthma", "copd", "heart_disease", "pregnancy", "diabetes", "elderly", "children", "none"]
Audience = Literal["general", "travellers", "caregivers"]
ReviewStatus = Literal["needs_medical_review", "reviewed"]

TOPICS: Final = get_args(Topic)
CONDITIONS: Final = get_args(Condition)

# Words used in the embedding text so that a question about "my father with heart
# disease" also matches a card tagged heart_disease / elderly.
TOPIC_LABELS: Final[dict[str, str]] = {
    "heat": "heat, hot weather, heat wave",
    "cold": "cold weather, cold wave",
    "air_quality": "air pollution, AQI, smog",
    "uv": "UV index, sun",
    "altitude": "high altitude, mountains",
    "vector_borne": "mosquitoes, dengue, malaria",
    "travel_general": "travel, trip",
    "hydration": "drinking water, dehydration",
    "emergency_signs": "emergency, warning signs",
}
CONDITION_LABELS: Final[dict[str, str]] = {
    "asthma": "asthma",
    "copd": "COPD",
    "heart_disease": "heart disease",
    "pregnancy": "pregnancy",
    "diabetes": "diabetes",
    "elderly": "older adults, elderly",
    "children": "children",
    "none": "everyone",
}

# ---- Cards ----
CARD_MIN_WORDS: Final = 80
CARD_MAX_WORDS: Final = 300

# ---- Chunking ----
# Token counts are ESTIMATED from words (English text with this model's WordPiece
# tokenizer is about 1.3 tokens per word). The model reads at most 512 tokens, so a
# chunk of at most 400 estimated tokens plus the title always fits.
TOKENS_PER_WORD: Final = 1.3
CHUNK_MAX_TOKENS: Final = 400
CHUNK_TARGET_TOKENS: Final = 300  # a new chunk starts once this is reached at a paragraph end
CHUNK_OVERLAP_TOKENS: Final = 40  # words carried over from the previous chunk

# ---- Retrieval ----
# bge-small-en-v1.5 recommends this instruction for short queries that look for passages.
QUERY_INSTRUCTION: Final = "Represent this sentence for searching relevant passages: "
DEFAULT_K: Final = 4
MAX_K: Final = 8
CANDIDATES_PER_RESULT: Final = 4  # chunks fetched per wanted result before de-duplication by card
MAX_QUERY_CHARS: Final = 500
