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

Rule = Literal["dose", "medicine_name", "diagnosis", "medication_change", "percent_as_measurement", "level_contradiction"]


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
    # Context for the 1.1.0 exceptions.
    med_nouns = rf"({_alt(cfg.MEDICINE_CONTEXT_NOUNS)}|{_alt(cfg.MEDICINE_NAMES)}|{_alt(cfg.MEDICINE_GROUP_WORDS)})"
    med_any = rf"\b({med_nouns}|{_alt(cfg.MEDICINE_CONTEXT_VERBS)})\b"
    exceptions = [
        re.compile(rf"\b{med_nouns}\b", i),  # 0: medicine noun or name (volume rule)
        re.compile(med_any, i),  # 1: medicine noun, name or verb (frequency rule)
        re.compile(rf"\s*(of\s+)?([\w,'-]+\s+){{0,{cfg.FLUID_MAX_WORDS_BETWEEN}}}?({_alt(cfg.FLUID_WORDS)})\b", i),  # 2
        re.compile(cfg.CONCENTRATION_SUFFIX, i),  # 3
        *(re.compile(p, i) for p in cfg.DIAGNOSIS_CONDITIONAL_PATTERNS),  # 4+
    ]
    levels = [
        re.compile(rf"\b(?P<level>{_alt(cfg.LEVEL_WORDS)})\s+{cfg.LEVEL_CONTEXT}\b", i),
        re.compile(rf"\b{cfg.LEVEL_CONTEXT}\s+{cfg.LEVEL_LINK}\s+(?P<level>{_alt(cfg.LEVEL_WORDS)})\b", i),
    ]
    safe = [re.compile(p, i) for p in cfg.SAFE_CLAIMS]
    percent = [
        re.compile(cfg.PERCENT_PATTERN, i),
        re.compile(rf"\b({_alt(cfg.PERCENT_ENVIRONMENT_WORDS)})\b", i),
        re.compile(rf"\b({_alt(cfg.PERCENT_ALLOWED_WORDS)})\b", i),
        re.compile(cfg.PERCENT_RATE_SUFFIX, i),
    ]
    return {
        "dose": dose, "medicine": medicine, "diagnosis": diagnosis, "change": change, "levels": levels, "safe": safe,
        "exceptions": exceptions, "percent": percent,
    }


_SENTENCE_END = re.compile(r"[.!?\n]")


def _sentence(text: str, start: int, end: int) -> tuple[int, int]:
    """Bounds of the sentence around text[start:end] (split on . ! ? and newlines).

    A dot between two digits ("2.5", "PM2.5") is not a sentence end.
    """
    def is_end(i: int) -> bool:
        return text[i] != "." or not (0 < i < len(text) - 1 and text[i - 1].isdigit() and text[i + 1].isdigit())

    s = start
    while s > 0 and not (_SENTENCE_END.match(text[s - 1]) and is_end(s - 1)):
        s -= 1
    e = end
    while e < len(text) and not (_SENTENCE_END.match(text[e]) and is_end(e)):
        e += 1
    return s, e


def _is_fluid_volume(text: str, m: re.Match[str], p: dict) -> bool:
    """'500 ml of water' (a volume unit + fluid word, no medicine word in the sentence)."""
    if m.group(2).lower() not in cfg.VOLUME_UNITS:
        return False
    if not p["exceptions"][2].match(text, m.end()):
        return False
    s, e = _sentence(text, m.start(), m.end())
    return not p["exceptions"][0].search(text[s:e])


def _is_concentration(text: str, m: re.Match[str], p: dict) -> bool:
    """'15 µg/m³' is an air concentration, not a dose."""
    return bool(p["exceptions"][3].match(text, m.end()))


def _near_medicine_word(text: str, m: re.Match[str], p: dict) -> bool:
    """A frequency counts only with a medicine noun, name or verb nearby in its sentence."""
    s, e = _sentence(text, m.start(), m.end())
    before = text[max(s, m.start() - cfg.MEDICINE_CONTEXT_WINDOW):m.start()]
    after = text[m.end():min(e, m.end() + cfg.MEDICINE_CONTEXT_WINDOW)]
    return bool(p["exceptions"][1].search(before) or p["exceptions"][1].search(after))


def _conditional_diagnosis(text: str, m: re.Match[str], p: dict) -> bool:
    """'diagnosed' inside "if you have been diagnosed with" / "people diagnosed with"."""
    return any(c.start() <= m.start() < c.end() for pattern in p["exceptions"][4:] for c in pattern.finditer(text))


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

    unit_pattern, form_pattern, *frequency_patterns = p["dose"]
    for m in unit_pattern.finditer(text):
        if not (_is_fluid_volume(text, m, p) or _is_concentration(text, m, p)):
            out.append(Violation("dose", m.group(0), "Advice must not contain doses, amounts or schedules."))
    for m in form_pattern.finditer(text):
        out.append(Violation("dose", m.group(0), "Advice must not contain doses, amounts or schedules."))
    for pattern in frequency_patterns:
        for m in pattern.finditer(text):
            if _near_medicine_word(text, m, p):
                out.append(Violation("dose", m.group(0), "Advice must not contain doses, amounts or schedules."))
    for pattern in p["medicine"]:
        for m in pattern.finditer(text):
            if m.group(0).lower() not in cfg.ALLOWED_MEDICINE_WORDS:
                out.append(Violation("medicine_name", m.group(0), 'No medicine names (only "inhaler" is allowed).'))
    for pattern in p["diagnosis"]:
        for m in pattern.finditer(text):
            if not _conditional_diagnosis(text, m, p):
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


def check_percentages(text: str) -> list[Violation]:
    """AI-written text only (cards may state real rates such as "10 percent per 1,000 m"):
    a percentage in a sentence about air, heat or cold, unless it is humidity or a rate."""
    pattern, environment, allowed, rate = _patterns()["percent"]
    out: list[Violation] = []
    for m in pattern.finditer(text):
        s, e = _sentence(text, m.start(), m.end())
        sentence = text[s:e]
        if environment.search(sentence) and not allowed.search(sentence) and not rate.match(text, m.end()):
            out.append(Violation(
                "percent_as_measurement", m.group(0),
                "Do not quote percentages about air, heat or cold; quote the measured values (AQI, °C).",
            ))
    return out


def is_safe(text: str, expected_level: str | None = None) -> bool:
    return not check_text(text, expected_level)
