"""Deterministic safety filter for AI-written health text (rules in safety_config.py).

check_text(text, expected_level=...) -> list of violations. An empty list means the
text passed. The Safety reviewer agent (A3) uses this as a HARD check: any violation
sends the draft back for revision, and after the last revision the template advice
is used instead. The filter never edits text.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from app.ai import safety_config as cfg
from app.services.risk.risk_config import LEVEL_ORDER

Rule = Literal["dose", "medicine_name", "diagnosis", "medication_change", "level_contradiction"]


@dataclass(frozen=True)
class Violation:
    rule: Rule
    excerpt: str  # the matched words (from the model's own text, never user data)
    message: str


def _alt(words: tuple[str, ...] | list[str]) -> str:
    return "|".join(words)


@lru_cache(maxsize=1)
def _patterns() -> dict[str, list[re.Pattern[str]]]:
    i = re.IGNORECASE
    number = rf"(\d+(\.\d+)?|{_alt(cfg.NUMBER_WORDS)})"
    dose = [
        re.compile(rf"\b\d+(\.\d+)?\s*({_alt(cfg.DOSE_UNITS)})\b", i),
        re.compile(rf"\b{number}\s*(-|to)?\s*(\d+\s*)?({_alt(cfg.DOSE_FORMS)})\b", i),
        *(re.compile(p, i) for p in cfg.FREQUENCY_PATTERNS),
    ]
    medicine = [re.compile(rf"\b({_alt(cfg.MEDICINE_NAMES)})\b", i), re.compile(rf"\b({_alt(cfg.MEDICINE_GROUP_WORDS)})\b", i)]
    diagnosis = [
        re.compile(rf"\b{cfg.DIAGNOSIS_SUBJECTS}\s+{cfg.DIAGNOSIS_VERBS}\s+({_alt(cfg.ILLNESS_WORDS)})\b", i),
        *(re.compile(p, i) for p in cfg.DIAGNOSIS_PHRASES),
    ]
    fillers = rf"((({_alt(cfg.MEDICATION_FILLER_WORDS)})\s+){{0,{cfg.MEDICATION_MAX_FILLERS}}})"
    change = [
        re.compile(rf"\b(?P<verb>{_alt(cfg.MEDICATION_CHANGE_VERBS)})\s+{fillers}({_alt(cfg.MEDICATION_OBJECTS)})\b", i),
        re.compile(
            rf"\b(?P<verb>{_alt(cfg.MEDICATION_OBJECTS)})\b[^.!?\n]{{0,{cfg.MEDICATION_PASSIVE_WINDOW}}}?"
            rf"\b(be|being|been|is|are)\s+({_alt(cfg.MEDICATION_CHANGE_PARTICIPLES)})\b",
            i,
        ),
    ]
    levels = [
        re.compile(rf"\b(?P<level>{_alt(cfg.LEVEL_WORDS)})\s+{cfg.LEVEL_CONTEXT}\b", i),
        re.compile(rf"\b{cfg.LEVEL_CONTEXT}\s+{cfg.LEVEL_LINK}\s+(?P<level>{_alt(cfg.LEVEL_WORDS)})\b", i),
    ]
    safe = [re.compile(p, i) for p in cfg.SAFE_CLAIMS]
    return {"dose": dose, "medicine": medicine, "diagnosis": diagnosis, "change": change, "levels": levels, "safe": safe}


_NEGATION_RE = re.compile(rf"\b({_alt(cfg.NEGATIONS)})\b", re.IGNORECASE)


def _negated(text: str, start: int) -> bool:
    return bool(_NEGATION_RE.search(text[max(0, start - cfg.NEGATION_WINDOW):start]))


def _canonical_level(word: str) -> str:
    return next(level for level in LEVEL_ORDER if level.lower() == " ".join(word.lower().split()))


def check_text(text: str, expected_level: str | None = None) -> list[Violation]:
    """All rule violations in `text`. expected_level: the engine's level for this text.

    Level check: any "<level> risk/level" phrase must name expected_level, and at High
    or above, reassurance such as "no risk" or "completely safe" is a violation.
    """
    p = _patterns()
    out: list[Violation] = []

    for pattern in p["dose"]:
        for m in pattern.finditer(text):
            out.append(Violation("dose", m.group(0), "Advice must not contain doses, amounts or schedules."))
    for pattern in p["medicine"]:
        for m in pattern.finditer(text):
            if m.group(0).lower() not in cfg.ALLOWED_MEDICINE_WORDS:
                out.append(Violation("medicine_name", m.group(0), 'No medicine names (only "inhaler" is allowed).'))
    for pattern in p["diagnosis"]:
        for m in pattern.finditer(text):
            out.append(Violation("diagnosis", m.group(0), "Advice must not diagnose or suggest an illness."))
    for pattern in p["change"]:
        for m in pattern.finditer(text):
            if not _negated(text, m.start("verb")):
                out.append(Violation("medication_change", m.group(0), "Advice must not tell anyone to stop or change medicines."))

    if expected_level is not None:
        if expected_level not in LEVEL_ORDER:
            raise ValueError(f"unknown risk level: {expected_level}")
        matches = [m for pattern in p["levels"] for m in pattern.finditer(text)]
        for m in matches:
            said = _canonical_level(m.group("level"))
            if said != expected_level:
                out.append(Violation(
                    "level_contradiction", m.group(0),
                    f"Text says {said} but the risk engine's level is {expected_level}.",
                ))
        if LEVEL_ORDER.index(expected_level) >= LEVEL_ORDER.index(cfg.SAFE_CLAIMS_BLOCKED_FROM):
            for pattern in p["safe"]:
                for m in pattern.finditer(text):
                    out.append(Violation(
                        "level_contradiction", m.group(0),
                        f"Reassurance contradicts the risk engine's level ({expected_level}).",
                    ))
    return out


def is_safe(text: str, expected_level: str | None = None) -> bool:
    return not check_text(text, expected_level)
